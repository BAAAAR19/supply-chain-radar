"""Monthly batch scoring (Cloud Run job, triggered by Cloud Scheduler through Workflows).

    python -m serving.score --date 2026-11-30

1. builds the dependency graph as of the date (graph/builder.py),
2. rebuilds features for that date with the same dbt models (`--target live`),
3. checks whether GH Archive is complete for the trailing 12 months; if not, scores with the
   fallback model trained without GitHub features and sets degraded=true (missing activity is
   never filled with zeros: the model would read that as abandonment),
4. writes serving.package_risk (one partition per scoring date) and a Parquet copy in GCS.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import google.cloud.storage as storage
import lightgbm as lgb
import numpy as np
import pandas as pd
from google.cloud import bigquery

from common import bq, config
from ml import features as F
from ml.export import bucket_name, export

log = logging.getLogger("score")
MODEL_DIR = Path("artifacts/model")
OUT = Path("artifacts/serving/package_risk.parquet")
GH_MIN_SHARE = 0.5  # a month with under half the reference volume counts as incomplete


def gh_archive_status(as_of: str) -> tuple[bool, list[str]]:
    """True if every one of the 12 months before `as_of` has GH Archive volume and is ingested."""
    end = pd.Timestamp(as_of).to_period("M")
    months = [(end - i).strftime("%Y%m") for i in range(0, 12)]
    if pd.Timestamp(as_of) != pd.Timestamp(as_of) + pd.offsets.MonthEnd(0):
        months = [(end - i).strftime("%Y%m") for i in range(1, 13)]
    counts = bq.query_df(
        "SELECT table_id, row_count FROM `githubarchive.month.__TABLES__`",
        phase="p4",
        component="gh_status",
        max_gb=1,
    ).set_index("table_id")["row_count"]
    reference = float(counts.reindex([f"2025{m:02d}" for m in range(1, 6)]).median())
    problems = [
        f"{m}: {int(counts.get(m, 0)):,} events"
        for m in months
        if counts.get(m, 0) < GH_MIN_SHARE * reference
    ]
    ingested = bq.query_df(
        f"""SELECT partition_id
            FROM `{config.project_id()}.{config.RAW}.INFORMATION_SCHEMA.PARTITIONS`
            WHERE table_name = 'gh_actor_monthly' AND total_rows > 0""",
        phase="p4",
        component="gh_status",
        max_gb=1,
    )["partition_id"].tolist()
    problems += [f"{m}: not ingested" for m in months if m not in ingested]
    return not problems, problems


def _fmt(feature: str, value: Any) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "unknown"
    if feature in {"popularity_pct", "top_contributor_push_share", "prerelease_share"}:
        return f"{100 * float(value):.0f}%"
    if feature in {"growth_6m"}:
        return f"×{float(value):.2f}"
    if feature in {"pagerank"}:
        return f"{float(value):.1f}× average"
    if isinstance(value, bool | np.bool_) or feature.startswith(
        ("has_", "supports_", "declares_", "maintainer_")
    ):
        return "yes" if float(value) >= 0.5 else "no"
    return f"{float(value):,.0f}"


def top_reasons(
    contrib: np.ndarray, X: pd.DataFrame, feats: list[str], k: int = 3
) -> list[list[str]]:
    """The k features pushing each score up the most (SHAP values from LightGBM)."""
    out = []
    values = X.to_numpy()
    for i in range(len(X)):
        order = np.argsort(-contrib[i])
        reasons = []
        for j in order[:k]:
            if contrib[i, j] <= 0:
                break
            reasons.append(f"{F.DESCRIPTIONS[feats[j]]}: {_fmt(feats[j], values[i, j])}")
        out.append(reasons)
    return out


def risk_tier(pct: float) -> str:
    for cut, name in ((0.99, "top 1%"), (0.95, "top 5%"), (0.90, "top 10%"), (0.75, "top 25%")):
        if pct >= cut:
            return name
    return "lower"


def popularity_tier(pct: float) -> str:
    if pct is None or np.isnan(pct):
        return "unknown"
    if pct >= 0.99:
        return "top 1% by downloads"
    if pct >= 0.90:
        return "top 10% by downloads"
    if pct >= 0.50:
        return "top half by downloads"
    return "long tail"


def load_model(version: str) -> tuple[lgb.Booster, lgb.Booster, dict[str, Any]]:
    d = MODEL_DIR / version
    cal = json.loads((d / "calibrator.json").read_text())
    return (
        lgb.Booster(model_file=str(d / "model.txt")),
        lgb.Booster(model_file=str(d / "fallback.txt")),
        cal,
    )


# Isotonic steps above the 99.9th percentile rest on one or two validation packages (the very top
# step is 1.0), so probabilities are capped at the calibrator's value there: every reported
# probability is backed by at least ~160 validation packages.
CAP_PERCENTILE = 0.999


# The calibrator maps a within-snapshot percentile to a probability, so a percentile must mean the
# same thing live as in validation. Download counts in 2026 are several times 2023's (mirrors, CI),
# so the >= 1,000 downloads universe is ~2.6x larger, and the extra low-traffic packages would
# push every percentile up. Live percentiles are taken against the same number of packages the
# calibrator saw: the REFERENCE_UNIVERSE most-downloaded live packages.
REFERENCE_UNIVERSE = 164_152  # validation snapshot 2023-06-30


def reference_percentile(raw: np.ndarray, downloads: np.ndarray) -> np.ndarray:
    n = min(REFERENCE_UNIVERSE, len(raw))
    ref = np.sort(raw[np.argsort(-downloads, kind="stable")[:n]])
    lo = np.searchsorted(ref, raw, side="left")
    hi = np.searchsorted(ref, raw, side="right")
    return np.clip((lo + hi) / 2 / n, 0.0, 1.0)


def probability_cap(cal: dict[str, Any]) -> float:
    return float(np.interp(CAP_PERCENTILE, cal["x"], cal["y"]))


def score_frame(df: pd.DataFrame, version: str, degraded: bool) -> pd.DataFrame:
    model, fallback, cal = load_model(version)
    feats = F.FALLBACK_FEATURES if degraded else F.FEATURES
    booster = fallback if degraded else model
    X = df[feats].astype(float)
    raw = np.asarray(booster.predict(X.to_numpy()))
    contrib = np.asarray(booster.predict(X.to_numpy(), pred_contrib=True))[:, :-1]
    pct = reference_percentile(raw, df["downloads_6m"].astype(float).fillna(0).to_numpy())
    prob = np.minimum(np.interp(pct, cal["x"], cal["y"]), probability_cap(cal))
    return pd.DataFrame(
        {
            "package": df["package"].to_numpy(),
            "score": raw,
            "probability": prob,
            "risk_pct": pct,
            "risk_tier": [risk_tier(float(p)) for p in pct],
            "popularity_tier": [popularity_tier(p) for p in df["popularity_pct"].astype(float)],
            "reasons": top_reasons(contrib, X, feats),
            "transitive_dependents": df["transitive_dependents"].astype("Int64").to_numpy(),
            "degraded": degraded,
            "model_version": version,
            "feature_date": pd.to_datetime(df["snapshot_date"]).dt.date.to_numpy(),
            "scored_at": datetime.now(UTC),
        }
    )


LIVE = Path("data/live")

# dbt from the same environment as this interpreter (a venv need not be on PATH).
DBT = shutil.which("dbt", path=str(Path(sys.executable).parent)) or "dbt"


def build_features(as_of: str) -> pd.DataFrame:
    from graph.builder import build_one, write

    write(build_one(as_of), as_of)
    env = {**os.environ, "RADAR_PROJECT": config.project_id(), "DBT_PROFILES_DIR": "."}
    subprocess.run(
        [
            DBT,
            "run",
            "--target",
            "live",
            "-s",
            "intermediate",
            "features_snapshot",
            "--vars",
            json.dumps({"live_snapshot_date": as_of}),
        ],
        cwd="dbt",
        env=env,
        check=True,
    )
    export("live_marts.features_snapshot", "exports/live", LIVE)
    return load_live()


def load_live() -> pd.DataFrame:
    df = pd.concat([pd.read_parquet(f) for f in sorted(LIVE.glob("*.parquet"))], ignore_index=True)
    for c in F.FEATURES:
        df[c] = df[c].astype(float)
    return df


def write_outputs(scores: pd.DataFrame, as_of: str) -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    scores.to_parquet(OUT, index=False)
    bq.ensure_dataset(config.SERVING, "Monthly package risk scores (serving/score.py).")
    table = f"{config.project_id()}.{config.SERVING}.package_risk"
    cfg = bigquery.LoadJobConfig(
        write_disposition="WRITE_TRUNCATE",
        time_partitioning=bigquery.TimePartitioning(
            type_=bigquery.TimePartitioningType.DAY, field="feature_date"
        ),
        clustering_fields=["package"],
    )
    dest = f"{table}${as_of.replace('-', '')}"
    bq.client().load_table_from_dataframe(scores, dest, job_config=cfg).result()
    bucket = storage.Client().bucket(bucket_name())
    for name in ("latest", as_of):
        bucket.blob(f"serving/package_risk/{name}.parquet").upload_from_filename(str(OUT))
    log.info("wrote %d scores to %s and gs://%s/serving/", len(scores), dest, bucket_name())


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--date", default=date.today().isoformat())
    p.add_argument("--model-version", default="v1")
    p.add_argument(
        "--skip-build",
        action="store_true",
        help="rescore the features already exported to data/live",
    )
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    complete, problems = gh_archive_status(args.date)
    if not complete:
        log.warning("GH Archive incomplete, scoring with the fallback model: %s", problems[:6])
    df = load_live() if args.skip_build else build_features(args.date)
    scores = score_frame(df, args.model_version, degraded=not complete)
    write_outputs(scores, args.date)
    print(
        scores.sort_values("risk_pct", ascending=False)
        .head(15)[["package", "probability", "risk_tier", "popularity_tier", "reasons"]]
        .to_string()
    )


if __name__ == "__main__":
    main()
