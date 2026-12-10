"""Load the OSV PyPI export into BigQuery.

The export is a zip of JSON files. It is only ever read as data.

Output tables (dataset `raw`):
  osv_pypi        one row per (vulnerability group, affected package), non-malicious, not withdrawn
  osv_malicious   one row per (MAL- entry, affected package), kept for v2

A vulnerability usually appears several times under different ids (GHSA-..., PYSEC-...,
CVE-...). Entries that share any id or alias are merged into one group with union-find, and the
group's first-seen time is the earliest `published` (or GHSA's `nvd_published_at`) across all
of them.
"""

from __future__ import annotations

import argparse
import json
import logging
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from common.names import normalize

log = logging.getLogger(__name__)

SEVERITY_ORDER = {"LOW": 1, "MODERATE": 2, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}


def _ts(value: str | None) -> datetime | None:
    if not value:
        return None
    return pd.Timestamp(value).tz_convert("UTC").to_pydatetime()


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # keep the lexicographically smallest id as root so group ids are stable
            if rb < ra:
                ra, rb = rb, ra
            self.parent[rb] = ra


def read_entries(zip_path: Path) -> list[dict[str, Any]]:
    entries = []
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            if not info.filename.endswith(".json"):
                continue
            with zf.open(info) as fh:
                entries.append(json.load(fh))
    return entries


def _severity(entry: dict[str, Any]) -> str | None:
    sev = (entry.get("database_specific") or {}).get("severity")
    if isinstance(sev, str):
        return sev.upper()
    for aff in entry.get("affected", []):
        s = (aff.get("ecosystem_specific") or {}).get("severity")
        if isinstance(s, str):
            return s.upper()
    return None


def flatten(entries: list[dict[str, Any]]) -> tuple[pd.DataFrame, pd.DataFrame]:
    uf = _UnionFind()
    for e in entries:
        uf.find(e["id"])
        for a in e.get("aliases") or []:
            uf.union(e["id"], a)
        # `upstream` and `related` are looser links; only aliases mean "same vulnerability".

    group_first: dict[str, datetime] = {}
    for e in entries:
        if e.get("withdrawn"):
            continue
        times = [
            _ts(e.get("published")),
            _ts((e.get("database_specific") or {}).get("nvd_published_at")),
        ]
        times_ok = [t for t in times if t is not None]
        if not times_ok:
            continue
        g = uf.find(e["id"])
        t = min(times_ok)
        if g not in group_first or t < group_first[g]:
            group_first[g] = t

    rows: list[dict[str, Any]] = []
    mal_rows: list[dict[str, Any]] = []
    for e in entries:
        g = uf.find(e["id"])
        is_mal = e["id"].startswith("MAL-")
        for aff in e.get("affected", []):
            pkg = aff.get("package") or {}
            if pkg.get("ecosystem") != "PyPI" or not pkg.get("name"):
                continue
            row = {
                "osv_id": e["id"],
                "group_id": g,
                "package": normalize(pkg["name"]),
                "published": _ts(e.get("published")),
                "modified": _ts(e.get("modified")),
                "withdrawn": _ts(e.get("withdrawn")),
                "aliases": ",".join(sorted(e.get("aliases") or [])),
                "severity": _severity(e),
                "first_seen": group_first.get(g),
            }
            (mal_rows if is_mal else rows).append(row)

    df = pd.DataFrame(rows)
    # Drop withdrawn entries; a group is dropped only if every entry in it was withdrawn.
    df = df[df["withdrawn"].isna()]
    df = df[df["first_seen"].notna()]
    mal = pd.DataFrame(mal_rows)
    return df, mal


def advisory_groups(df: pd.DataFrame) -> pd.DataFrame:
    """One row per (group, package): the grain the labels use."""
    df = df.assign(sev_rank=df["severity"].map(SEVERITY_ORDER).fillna(0).astype(int))
    out = (
        df.groupby(["group_id", "package"], as_index=False)
        .agg(
            first_seen=("first_seen", "min"),
            osv_ids=("osv_id", lambda s: ",".join(sorted(set(s)))),
            sev_rank=("sev_rank", "max"),
        )
        .sort_values(["package", "first_seen"])
    )
    inv = {v: k for k, v in SEVERITY_ORDER.items() if k != "MEDIUM"}
    out["max_severity"] = out["sev_rank"].map(inv)
    return out.drop(columns="sev_rank")


def audit(df: pd.DataFrame, mal: pd.DataFrame) -> dict[str, Any]:
    by_group = df.groupby("group_id")["published"]
    sizes = by_group.size()
    spread_days = (by_group.max() - by_group.min()).dt.days.astype(float)
    multi: pd.Series = spread_days[sizes > 1]
    groups = advisory_groups(df)
    return {
        "entries_non_malicious": int(df["osv_id"].nunique()),
        "groups": int(df["group_id"].nunique()),
        "group_package_rows": len(groups),
        "malicious_entries": int(mal["osv_id"].nunique()) if len(mal) else 0,
        "groups_with_multiple_entries": len(multi),
        "share_multi_with_published_diff_gt_30d": round(float((multi > 30).mean()), 3),
        "median_published_diff_days": float(multi.median()) if len(multi) else None,
        "groups_by_first_seen_year": groups.assign(y=groups["first_seen"].dt.year)
        .groupby("y")
        .size()
        .to_dict(),
    }


def load(df: pd.DataFrame, table: str) -> None:
    from google.cloud import bigquery

    from common import bq, config

    bq.ensure_dataset(config.RAW, "Owned extracts of public sources (Phase 1).")
    job_cfg = bigquery.LoadJobConfig(
        write_disposition="WRITE_TRUNCATE",
        clustering_fields=["package"],
        time_partitioning=bigquery.TimePartitioning(
            type_=bigquery.TimePartitioningType.MONTH, field="first_seen"
        ),
    )
    dest = f"{config.project_id()}.{config.RAW}.{table}"
    bq.client().load_table_from_dataframe(df, dest, job_config=job_cfg).result()
    log.info("loaded %s rows into %s", len(df), dest)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--zip", default="data/osv/pypi_all.zip")
    p.add_argument("--audit-only", action="store_true")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO)
    df, mal = flatten(read_entries(Path(args.zip)))
    print(json.dumps(audit(df, mal), indent=2, default=str))
    if args.audit_only:
        return
    groups = advisory_groups(df)
    load(groups, "osv_pypi")
    if len(mal):
        mal = mal.assign(first_seen=mal["published"])
        load(mal.drop(columns=["withdrawn"]), "osv_malicious")


if __name__ == "__main__":
    main()
