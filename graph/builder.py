"""Build the PyPI dependency graph as of each snapshot date and write node metrics to BigQuery.

    python -m graph.builder                      # every date in the snapshots seed
    python -m graph.builder --date 2026-12-01    # one date (live scoring)
    python -m graph.builder --validate           # compare 2026-11-30 against deps.dev

For each package, the release used is the latest non-prerelease uploaded by the end of the
snapshot day (a prerelease only when there is nothing else). If that release has no
requires_dist and ships no wheel, its metadata is probably missing rather than empty, so the
most recent earlier release with requires_dist is used instead.
"""

from __future__ import annotations

import argparse
import csv
import logging
from pathlib import Path

import pandas as pd
from google.cloud import bigquery

from common import bq, config
from graph.metrics import compute_metrics

log = logging.getLogger("graph")
SEED = Path(__file__).resolve().parents[1] / "dbt" / "seeds" / "snapshots.csv"
DATASET = "graph"

SNAPSHOT_SQL = """
WITH r AS (
  SELECT package, deps, has_requires_dist, has_wheel, is_prerelease, upload_time
  FROM `{project}.staging.stg_releases`
  WHERE upload_time < TIMESTAMP(DATE_ADD(DATE(@snapshot_date), INTERVAL 1 DAY))
),
latest AS (
  SELECT package,
    ARRAY_AGG(STRUCT(deps, has_requires_dist, has_wheel, upload_time)
              ORDER BY is_prerelease, upload_time DESC LIMIT 1)[OFFSET(0)] AS l
  FROM r GROUP BY package
),
fallback AS (
  SELECT package,
    ARRAY_AGG(STRUCT(deps) ORDER BY is_prerelease, upload_time DESC LIMIT 1)[OFFSET(0)].deps AS deps
  FROM r WHERE has_requires_dist GROUP BY package
)
SELECT latest.package,
  IF(NOT l.has_requires_dist AND NOT l.has_wheel AND fallback.deps IS NOT NULL,
     fallback.deps, l.deps) AS deps,
  NOT l.has_requires_dist AND NOT l.has_wheel AND fallback.deps IS NOT NULL AS used_fallback,
  (SELECT MAX(upload_time) FROM r) AS max_source_event_time
FROM latest LEFT JOIN fallback USING (package)
"""


def snapshot_dates() -> list[str]:
    with SEED.open() as fh:
        return [row["snapshot_date"] for row in csv.DictReader(fh)]


def load_snapshot(date: str) -> pd.DataFrame:
    sql = SNAPSHOT_SQL.format(project=config.project_id())
    return bq.query_df(
        sql, phase="p2", component="graph_snapshot", max_gb=10, params={"snapshot_date": date}
    )


def build_one(date: str) -> pd.DataFrame:
    rel = load_snapshot(date)
    nodes = sorted(rel["package"].unique())
    known = set(nodes)
    edges = rel[["package", "deps"]].explode("deps").dropna()
    edges = edges.rename(columns={"deps": "dependency"})
    edges = edges[edges["dependency"].isin(known)].drop_duplicates()
    log.info(
        "%s: %d nodes, %d edges, %.1f%% used fallback metadata",
        date,
        len(nodes),
        len(edges),
        100 * rel["used_fallback"].mean(),
    )
    m = compute_metrics(edges, nodes)
    m.insert(0, "snapshot_date", pd.Timestamp(date).date())
    m["max_source_event_time"] = rel["max_source_event_time"].iloc[0]
    return m


def write(metrics: pd.DataFrame, date: str) -> None:
    bq.ensure_dataset(DATASET, "Dependency-graph node metrics per snapshot (graph/builder.py).")
    table = f"{config.project_id()}.{DATASET}.node_metrics"
    cfg = bigquery.LoadJobConfig(
        write_disposition="WRITE_TRUNCATE",
        time_partitioning=bigquery.TimePartitioning(
            type_=bigquery.TimePartitioningType.DAY, field="snapshot_date"
        ),
        clustering_fields=["package"],
    )
    # Overwrite exactly this snapshot's partition, so reruns are idempotent.
    dest = f"{table}${date.replace('-', '')}"
    bq.client().load_table_from_dataframe(metrics, dest, job_config=cfg).result()
    log.info("wrote %d rows to %s", len(metrics), dest)


def validate(date: str = "2026-11-30") -> dict[str, float]:
    """Spearman correlation of our direct-dependent counts with deps.dev's for one snapshot."""
    ours = bq.query_df(
        f"""SELECT package, direct_dependents FROM `{config.project_id()}.{DATASET}.node_metrics`
            WHERE snapshot_date = DATE('{date}')""",
        phase="p2",
        component="graph_validate",
        max_gb=1,
    )
    theirs = bq.query_df(
        f"""SELECT dependency AS package, COUNT(DISTINCT package) AS depsdev_direct_dependents
            FROM `{config.project_id()}.{config.RAW}.depsdev_graph_check` GROUP BY 1""",
        phase="p2",
        component="graph_validate",
        max_gb=1,
    )
    df = ours.merge(theirs, on="package", how="inner")
    top = df.nlargest(10_000, "depsdev_direct_dependents")
    res = {
        "packages_compared": float(len(df)),
        "spearman_all": float(
            df["direct_dependents"].corr(df["depsdev_direct_dependents"], method="spearman")
        ),
        "spearman_top10k": float(
            top["direct_dependents"].corr(top["depsdev_direct_dependents"], method="spearman")
        ),
        "pearson_log_top10k": float(
            (top["direct_dependents"] + 1)
            .apply("log")
            .corr((top["depsdev_direct_dependents"] + 1).apply("log"))
        ),
    }
    df["ratio"] = (df["direct_dependents"] + 1) / (df["depsdev_direct_dependents"] + 1)
    worst = df[df["depsdev_direct_dependents"] >= 50].sort_values("ratio")
    print("Largest disagreements (ours / deps.dev, packages with >= 50 deps.dev dependents):")
    print(pd.concat([worst.head(8), worst.tail(8)]).to_string(index=False))
    return res


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--date", action="append", help="snapshot date(s); default: the seed")
    p.add_argument("--validate", action="store_true")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    if args.validate:
        print(validate())
        return
    for date in args.date or snapshot_dates():
        write(build_one(date), date)


if __name__ == "__main__":
    main()
