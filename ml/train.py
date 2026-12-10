"""Phase 3: baselines, LightGBM, calibration, ablations and the single test run.

    python -m ml.train               # tune on train snapshots, evaluate on validation
    python -m ml.train --final       # also retrain on train + validation and touch test, once

Splits (see dbt/seeds/snapshots.csv): train 2019-12-31..2022-06-30 (labels close by
2023-06-30), validation 2023-06-30, test 2024-06-30. Tuning uses forward-chaining folds inside
the train snapshots: a fold's training snapshots all have label windows that closed by the
fold's evaluation snapshot. The same package appears in many snapshots, so random K-fold would
leak a package's future into its past.

Calibration maps a score's percentile rank within its snapshot to a probability, with
isotonic regression fitted on validation. Working on percentiles lets the calibrator fitted on
the train-only model's validation scores be reused by the final model and by live scoring.
"""

from __future__ import annotations

import argparse
import itertools
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ml import features as F
from ml.export import data_hash, load_local
from ml.metrics import (
    brier,
    calibration_table,
    ranking_metrics,
    within_decile_pr_auc,
)

log = logging.getLogger("ml")
VALID = "2023-06-30"
TEST = "2024-06-30"
RESULTS = Path("results")
ARTIFACTS = Path("artifacts/model")
SEED = 17

BASE_PARAMS: dict[str, Any] = {
    "objective": "binary",
    "learning_rate": 0.03,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 1.0,
    "verbose": -1,
    "seed": SEED,
    "deterministic": True,
    "num_threads": 4,
}
GRID = {
    "num_leaves": [15, 63],
    "min_child_samples": [100, 400],
    "num_boost_round": [300, 800],
}


def matrix(df: pd.DataFrame, feats: list[str]) -> np.ndarray:
    return df[feats].astype(float).to_numpy()


def fit_lgbm(df: pd.DataFrame, feats: list[str], params: dict[str, Any]) -> lgb.Booster:
    p = {**BASE_PARAMS, **params}
    rounds = int(p.pop("num_boost_round"))
    ds = lgb.Dataset(
        matrix(df, feats), label=df["y"].to_numpy(), feature_name=feats, free_raw_data=False
    )
    return lgb.train(p, ds, num_boost_round=rounds)


def predict(model: lgb.Booster, df: pd.DataFrame, feats: list[str]) -> np.ndarray:
    return np.asarray(model.predict(matrix(df, feats)))


def snapshot_percentile(df: pd.DataFrame, score: np.ndarray) -> np.ndarray:
    s = pd.Series(score, index=df.index)
    return s.groupby(df["snapshot_date"]).rank(pct=True, method="average").to_numpy()


# --- baselines ------------------------------------------------------------------------------


def baseline_scores(train: pd.DataFrame, ev: pd.DataFrame) -> dict[str, np.ndarray]:
    pop = ev["downloads_12m"].fillna(0).to_numpy()
    cols = ["downloads_12m", "package_age_days"]
    xt = np.log1p(train[cols].fillna(0).clip(lower=0).to_numpy())
    xe = np.log1p(ev[cols].fillna(0).clip(lower=0).to_numpy())
    lr = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
    lr.fit(xt, train["y"].to_numpy())
    # Past advisories; ties (most packages have none) broken by popularity, stated in the card.
    hist = ev["n_advisories_before"].fillna(0).to_numpy() + 1e-12 * np.log1p(pop)
    return {
        "B1 popularity (downloads 12m)": pop,
        "B2 logistic (log downloads + age)": lr.predict_proba(xe)[:, 1],
        "B3 past advisories": hist,
    }


# --- tuning ---------------------------------------------------------------------------------


@dataclass
class Fold:
    train_dates: list[str]
    eval_date: str


def forward_folds(dates: list[str]) -> list[Fold]:
    """Each fold evaluates one train snapshot, using only snapshots whose 12-month label
    window had closed by then."""
    folds = []
    for d in dates:
        cutoff = (pd.Timestamp(d) - pd.DateOffset(months=12)).date().isoformat()
        tr = [x for x in dates if x <= cutoff]
        if len(tr) >= 2:
            folds.append(Fold(tr, d))
    return folds


def tune(train: pd.DataFrame, feats: list[str]) -> tuple[dict[str, Any], pd.DataFrame]:
    dates = sorted(train["snapshot_date"].unique())
    folds = forward_folds(dates)
    log.info("forward-chaining folds: %s", [(f.train_dates, f.eval_date) for f in folds])
    rows = []
    keys = list(GRID)
    for values in itertools.product(*GRID.values()):
        params = dict(zip(keys, values, strict=True))
        scores = []
        for f in folds:
            tr = train[train["snapshot_date"].isin(f.train_dates)]
            ev = train[train["snapshot_date"] == f.eval_date]
            m = fit_lgbm(tr, feats, params)
            scores.append(ranking_metrics(ev["y"].to_numpy(), predict(m, ev, feats))["pr_auc"])
        rows.append(
            {
                **params,
                "cv_pr_auc": float(np.mean(scores)),
                "fold_pr_auc": [round(s, 4) for s in scores],
            }
        )
        log.info("params %s -> mean PR-AUC %.4f", params, rows[-1]["cv_pr_auc"])
    table = pd.DataFrame(rows).sort_values("cv_pr_auc", ascending=False)
    best = {k: table.iloc[0][k] for k in keys}
    best = {k: int(v) for k, v in best.items()}
    return best, table


# --- evaluation -----------------------------------------------------------------------------


def evaluate(ev: pd.DataFrame, scores: dict[str, np.ndarray]) -> pd.DataFrame:
    y = ev["y"].to_numpy()
    rows = []
    for name, s in scores.items():
        rows.append({"model": name, **ranking_metrics(y, s)})
    return pd.DataFrame(rows)


def fit_calibrator(ev: pd.DataFrame, score: np.ndarray) -> IsotonicRegression:
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
    iso.fit(snapshot_percentile(ev, score), ev["y"].to_numpy())
    return iso


def shap_importance(model: lgb.Booster, df: pd.DataFrame, feats: list[str]) -> pd.DataFrame:
    sample = df.sample(min(len(df), 20000), random_state=SEED)
    contrib = np.asarray(model.predict(matrix(sample, feats), pred_contrib=True))[:, :-1]
    imp = np.abs(contrib).mean(axis=0)
    return (
        pd.DataFrame({"feature": feats, "mean_abs_shap": imp})
        .sort_values("mean_abs_shap", ascending=False)
        .reset_index(drop=True)
    )


def save_model(
    version: str,
    model: lgb.Booster,
    fallback: lgb.Booster,
    iso: IsotonicRegression,
    meta: dict[str, Any],
) -> Path:
    out = ARTIFACTS / version
    out.mkdir(parents=True, exist_ok=True)
    model.save_model(str(out / "model.txt"))
    fallback.save_model(str(out / "fallback.txt"))
    (out / "calibrator.json").write_text(
        json.dumps(
            {
                "x": iso.X_thresholds_.tolist(),
                "y": iso.y_thresholds_.tolist(),
                "input": "percentile rank of the score within its snapshot",
            }
        )
    )
    (out / "features.json").write_text(
        json.dumps({"features": F.FEATURES, "fallback_features": F.FALLBACK_FEATURES}, indent=2)
    )
    (out / "metadata.json").write_text(json.dumps(meta, indent=2, default=str))
    return out


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40]


def fmt_table(df: pd.DataFrame) -> str:
    cols = ["model", "pr_auc", "p_at_100", "p_at_1000", "r_at_1000"]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in df[cols].itertuples(index=False):
        lines.append("| " + " | ".join([r[0]] + [f"{v:.4f}" for v in r[1:]]) + " |")
    return "\n".join(lines)


def main() -> None:
    import mlflow

    p = argparse.ArgumentParser()
    p.add_argument("--final", action="store_true", help="retrain on train+valid, touch test once")
    p.add_argument("--force-test", action="store_true", help="allow a second test run")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    RESULTS.mkdir(exist_ok=True)

    df = load_local()
    for c in F.FEATURES:
        if df[c].dtype == bool or df[c].dtype == object:
            df[c] = df[c].astype(float)
    dhash = data_hash(df)
    train = df[(df["role"] == "train") & df["label_complete"]]
    valid = df[df["snapshot_date"] == VALID]
    test = df[df["snapshot_date"] == TEST]
    assert pd.to_datetime(train["label_window_end"]).max() <= pd.Timestamp(VALID), "label leak"
    log.info(
        "rows: train %d, valid %d, test %d; data hash %s", len(train), len(valid), len(test), dhash
    )

    # SQLite store: the plain-folder store is in maintenance mode in MLflow 3.
    Path("mlruns").mkdir(exist_ok=True)
    mlflow.set_tracking_uri("sqlite:///mlruns/mlflow.db")
    if mlflow.get_experiment_by_name("supply-chain-radar") is None:
        mlflow.create_experiment("supply-chain-radar", artifact_location="mlruns/artifacts")
    mlflow.set_experiment("supply-chain-radar")
    with mlflow.start_run(run_name="validation"):
        mlflow.log_params({"data_hash": dhash, "train_rows": len(train), "valid_rows": len(valid)})
        best, grid = tune(train, F.FEATURES)
        mlflow.log_params(best)
        grid.to_csv(RESULTS / "tuning_grid.csv", index=False)

        model = fit_lgbm(train, F.FEATURES, best)
        fallback = fit_lgbm(train, F.FALLBACK_FEATURES, best)
        s_model = predict(model, valid, F.FEATURES)
        s_fallback = predict(fallback, valid, F.FALLBACK_FEATURES)
        scores = baseline_scores(train, valid)
        scores["LightGBM (all features)"] = s_model
        scores["LightGBM fallback (no GH Archive)"] = s_fallback
        val_table = evaluate(valid, scores)

        iso = fit_calibrator(valid, s_model)
        prob = iso.predict(snapshot_percentile(valid, s_model))

        ablations = []
        for fam in ["popularity", "graph", "gh_archive"]:
            feats = [f for f in F.FEATURES if f not in F.FAMILIES[fam]]
            m = fit_lgbm(train, feats, best)
            r = ranking_metrics(valid["y"].to_numpy(), predict(m, valid, feats))
            ablations.append({"without": fam, **r})
        abl = pd.DataFrame(ablations)
        full = ranking_metrics(valid["y"].to_numpy(), s_model)
        abl["pr_auc_drop"] = full["pr_auc"] - abl["pr_auc"]

        vd = valid.assign(
            model=s_model, pop=valid["downloads_12m"].fillna(0), hist=scores["B3 past advisories"]
        )
        dec = within_decile_pr_auc(vd, "model").rename(columns={"pr_auc": "model_pr_auc"})
        dec["popularity_pr_auc"] = within_decile_pr_auc(vd, "pop")["pr_auc"]
        dec["past_advisories_pr_auc"] = within_decile_pr_auc(vd, "hist")["pr_auc"]
        shap_imp = shap_importance(model, valid, F.FEATURES)
        cal = calibration_table(valid["y"].to_numpy(), prob)

        for name, value in zip(val_table["model"], val_table["pr_auc"], strict=True):
            mlflow.log_metric(f"valid_pr_auc_{slug(name)}", float(value))
        mlflow.log_metric("valid_brier", brier(valid["y"].to_numpy(), prob))

        base_rates = df.groupby("snapshot_date").agg(
            rows=("y", "size"), positives=("y", "sum"), positive_rate=("y", "mean")
        )
        out: dict[str, Any] = {
            "data_hash": dhash,
            "best_params": best,
            "rows_per_snapshot": base_rates.reset_index().to_dict(orient="records"),
            "validation": val_table.to_dict(orient="records"),
            "validation_brier": brier(valid["y"].to_numpy(), prob),
            "ablations_validation": abl.to_dict(orient="records"),
            "within_decile_validation": dec.to_dict(orient="records"),
            "shap_importance_validation": shap_imp.head(20).to_dict(orient="records"),
            "calibration_validation": cal.to_dict(orient="records"),
        }
        (RESULTS / "validation.json").write_text(json.dumps(out, indent=2, default=float))
        md = [
            "## Validation (2023-06-30 snapshot, labels to 2024-06-30)",
            "",
            fmt_table(val_table),
            "",
            f"Brier score (calibrated): {out['validation_brier']:.5f}",
        ]
        (RESULTS / "validation.md").write_text("\n".join(md) + "\n")
        print("\n".join(md))
        print(abl.to_string(index=False))
        print(dec.to_string(index=False))

        meta: dict[str, Any] = {
            "stage": "validation",
            "data_hash": dhash,
            "params": best,
            "trained_on": sorted(train["snapshot_date"].unique()),
        }
        path = save_model("v1-validation", model, fallback, iso, meta)
        mlflow.log_artifacts(str(path), artifact_path="model")

    if not args.final:
        return
    marker = RESULTS / "test.json"
    if marker.exists() and not args.force_test:
        raise SystemExit("The test snapshot has already been used once; pass --force-test.")

    with mlflow.start_run(run_name="final-test"):
        trval = pd.concat([train, valid])
        final = fit_lgbm(trval, F.FEATURES, best)
        final_fb = fit_lgbm(trval, F.FALLBACK_FEATURES, best)
        s_test = predict(final, test, F.FEATURES)
        scores = baseline_scores(trval, test)
        scores["LightGBM (all features)"] = s_test
        scores["LightGBM fallback (no GH Archive)"] = predict(final_fb, test, F.FALLBACK_FEATURES)
        test_table = evaluate(test, scores)
        prob_t = iso.predict(snapshot_percentile(test, s_test))
        td = test.assign(
            model=s_test, pop=test["downloads_12m"].fillna(0), hist=scores["B3 past advisories"]
        )
        dec_t = within_decile_pr_auc(td, "model").rename(columns={"pr_auc": "model_pr_auc"})
        dec_t["popularity_pr_auc"] = within_decile_pr_auc(td, "pop")["pr_auc"]
        dec_t["past_advisories_pr_auc"] = within_decile_pr_auc(td, "hist")["pr_auc"]
        res: dict[str, Any] = {
            "data_hash": dhash,
            "trained_on": sorted(trval["snapshot_date"].unique()),
            "test": test_table.to_dict(orient="records"),
            "test_brier": brier(test["y"].to_numpy(), prob_t),
            "within_decile_test": dec_t.to_dict(orient="records"),
            "calibration_test": calibration_table(test["y"].to_numpy(), prob_t).to_dict(
                orient="records"
            ),
            "shap_importance_final": shap_importance(final, test, F.FEATURES)
            .head(20)
            .to_dict(orient="records"),
        }
        marker.write_text(json.dumps(res, indent=2, default=float))
        md = [
            "## Test (2024-06-30 snapshot, labels to 2025-06-30) - run once",
            "",
            fmt_table(test_table),
            "",
            f"Brier score (calibrated): {res['test_brier']:.5f}",
        ]
        (RESULTS / "test.md").write_text("\n".join(md) + "\n")
        print("\n".join(md))
        print(dec_t.to_string(index=False))
        mlflow.log_params({"data_hash": dhash, **best})
        mlflow.log_metric("test_brier", float(res["test_brier"]))
        for name, value in zip(test_table["model"], test_table["pr_auc"], strict=True):
            mlflow.log_metric(f"test_pr_auc_{slug(name)}", float(value))
        meta = {
            "stage": "final",
            "data_hash": dhash,
            "params": best,
            "trained_on": res["trained_on"],
        }
        path = save_model("v1", final, final_fb, iso, meta)
        mlflow.log_artifacts(str(path), artifact_path="model")


if __name__ == "__main__":
    main()
