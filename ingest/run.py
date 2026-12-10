"""Idempotent ingest runner: copies only what the project needs out of the huge public tables.

    python -m ingest.run --table pypi_releases
    python -m ingest.run --table pypi_downloads_monthly --month 2021-03
    python -m ingest.run --table pypi_downloads_monthly --start 2019-01 --end 2024-06 --dry-run

Monthly tables are partitioned by month; a monthly run overwrites exactly one partition
(`table$YYYYMM`, WRITE_TRUNCATE), so reruns are safe. Every query passes through common.bq.run,
which dry-runs first and enforces the per-query cap and the monthly budget.
"""

from __future__ import annotations

import argparse
import calendar
import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from google.api_core.exceptions import NotFound
from google.cloud import bigquery

from common import bq, config

log = logging.getLogger("ingest")
SQL_DIR = Path(__file__).parent / "sql"

# GH Archive months used to resolve repo names to ids, and to find bot accounts.
REPO_ID_MONTHS = ["201906", "202012", "202206", "202312", "202506"]
BOT_MONTHS = ["202106", "202406"]
# PyPIRequirements has no snapshots before 2026; compare against the live graph date instead.
DEPSDEV_GRAPH_DATE = "2026-11-30"
DEPSDEV_MAP_DATE = "2025-06-30"


@dataclass
class Spec:
    sql: str
    monthly: bool = False
    partition_field: str | None = None
    partition_type: str = bigquery.TimePartitioningType.MONTH
    clustering: list[str] = field(default_factory=list)
    max_gb: float = config.DEFAULT_QUERY_CAP_GB


SPECS: dict[str, Spec] = {
    "pypi_releases": Spec(
        "pypi_releases.sql", False, "upload_time", clustering=["package"], max_gb=35
    ),
    "pypi_downloads_monthly": Spec(
        "pypi_downloads_monthly.sql", True, "month", clustering=["package"], max_gb=120
    ),
    "gh_bot_actors": Spec("gh_bot_actors.sql", False, None, clustering=["actor_id"], max_gb=10),
    "gh_repo_ids": Spec("gh_repo_ids.sql", False, None, clustering=["repo_id"], max_gb=30),
    "gh_actor_monthly": Spec(
        "gh_actor_monthly.sql", True, "month", clustering=["repo_id"], max_gb=10
    ),
    "gh_activity_monthly": Spec(
        "gh_activity_monthly.sql", True, "month", clustering=["repo_id"], max_gb=1
    ),
    "depsdev_graph_check": Spec(
        "depsdev_graph_check.sql", False, None, clustering=["package"], max_gb=15
    ),
}


def first_sunday(year: int, month: int) -> date:
    d = date(year, month, 1)
    return d + timedelta(days=(6 - d.weekday()) % 7)


def month_range(start: str, end: str) -> list[str]:
    y, m = map(int, start.split("-"))
    ey, em = map(int, end.split("-"))
    out = []
    while (y, m) <= (ey, em):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def nearest_depsdev_snapshot(target: str) -> str:
    sql = f"""
        SELECT FORMAT_TIMESTAMP('%Y-%m-%d', MAX(Time)) AS d
        FROM `{config.DEPSDEV}.Snapshots` WHERE DATE(Time) <= DATE('{target}')
    """
    return str(bq.query_df(sql, phase="p1", component="depsdev_snapshot", max_gb=1)["d"][0])


def render(spec: Spec, **fmt: str) -> str:
    text = (SQL_DIR / spec.sql).read_text()
    return text.format(project=config.project_id(), raw=config.RAW, **fmt)


def table_ref(name: str) -> str:
    return f"{config.project_id()}.{config.RAW}.{name}"


def table_exists(name: str) -> bool:
    try:
        bq.client().get_table(table_ref(name))
        return True
    except NotFound:
        return False


def existing_partitions(name: str) -> set[str]:
    if not table_exists(name):
        return set()
    sql = f"""
        SELECT partition_id FROM `{config.project_id()}.{config.RAW}.INFORMATION_SCHEMA.PARTITIONS`
        WHERE table_name = '{name}' AND total_rows > 0
    """
    df = bq.query_df(sql, phase="p1", component="partitions", max_gb=1)
    return set(df["partition_id"])


def _partitioning(spec: Spec) -> bigquery.TimePartitioning | None:
    if not spec.partition_field:
        return None
    return bigquery.TimePartitioning(type_=spec.partition_type, field=spec.partition_field)


def run_full(
    name: str, *, dry_run: bool, sql: str | None = None, params: dict | None = None
) -> int:
    spec = SPECS[name]
    sql = sql or render(spec)
    res = bq.run(
        sql,
        phase="p1",
        component=name,
        params=params,
        max_gb=spec.max_gb,
        destination=table_ref(name),
        time_partitioning=_partitioning(spec),
        clustering=spec.clustering or None,
        dry_run_only=dry_run,
    )
    return res.estimated_bytes


def run_month(name: str, month: str, *, dry_run: bool) -> int:
    spec = SPECS[name]
    y, m = map(int, month.split("-"))
    params: dict = {"month_start": f"{month}-01"}
    fmt: dict[str, str] = {}
    if name == "pypi_downloads_monthly":
        params["sample_day"] = first_sunday(y, m).isoformat()
        params["days_in_month"] = calendar.monthrange(y, m)[1]
    if name == "gh_actor_monthly":
        fmt["suffix"] = f"{y:04d}{m:02d}"
    sql = render(spec, **fmt)
    exists = table_exists(name)
    dest = f"{table_ref(name)}${y:04d}{m:02d}" if exists else table_ref(name)
    res = bq.run(
        sql,
        phase="p1",
        component=name,
        params=params,
        max_gb=spec.max_gb,
        destination=dest,
        write_disposition="WRITE_TRUNCATE",
        time_partitioning=None if exists else _partitioning(spec),
        clustering=None if exists else spec.clustering,
        dry_run_only=dry_run,
    )
    return res.estimated_bytes


def run_union(name: str, months: list[str], *, dry_run: bool) -> int:
    spec = SPECS[name]
    parts = [render(spec, suffix=s) for s in months]
    sql = "\nUNION DISTINCT\n".join(f"({p})" for p in parts)
    return run_full(name, dry_run=dry_run, sql=sql)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--table", required=True, choices=sorted(SPECS))
    p.add_argument("--month", help="YYYY-MM, for monthly tables")
    p.add_argument("--start", help="YYYY-MM, first month of a range")
    p.add_argument("--end", help="YYYY-MM, last month of a range")
    p.add_argument("--dry-run", action="store_true", help="only print bytes that would be scanned")
    p.add_argument("--skip-existing", action="store_true", help="skip months already loaded")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    bq.ensure_dataset(config.RAW, "Owned extracts of public sources (Phase 1).")

    name = args.table
    total = 0
    if SPECS[name].monthly:
        months = [args.month] if args.month else month_range(args.start, args.end)
        done = existing_partitions(name) if args.skip_existing else set()
        for month in months:
            if month.replace("-", "") in done:
                log.info("%s %s already loaded, skipping", name, month)
                continue
            total += run_month(name, month, dry_run=args.dry_run)
    elif name == "gh_repo_ids":
        total = run_union(name, REPO_ID_MONTHS, dry_run=args.dry_run)
    elif name == "gh_bot_actors":
        total = run_union(name, BOT_MONTHS, dry_run=args.dry_run)
    elif name == "depsdev_graph_check":
        snap = nearest_depsdev_snapshot(DEPSDEV_GRAPH_DATE)
        log.info("deps.dev snapshot for graph validation: %s", snap)
        total = run_full(name, dry_run=args.dry_run, params={"depsdev_snapshot": snap})
    else:
        total = run_full(name, dry_run=args.dry_run)
    verb = "would scan" if args.dry_run else "scanned"
    print(f"{name}: {verb} {total / config.GB:.2f} GB")


if __name__ == "__main__":
    main()
