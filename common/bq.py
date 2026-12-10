"""BigQuery wrapper that makes overspending hard.

Every query goes through `run`, which:
1. dry-runs the query to get the bytes it would scan,
2. refuses it if that exceeds the per-query cap,
3. refuses it if month-to-date bytes billed in this project plus the estimate would pass
   the monthly budget,
4. runs it with `maximum_bytes_billed` set, so BigQuery itself also enforces the cap,
5. labels the job so cost can be grouped by phase from INFORMATION_SCHEMA.JOBS.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from google.cloud import bigquery

from common import config

log = logging.getLogger(__name__)

_LABEL_OK = re.compile(r"[^a-z0-9_-]")


class BudgetError(RuntimeError):
    """Raised when a query would break a cost guardrail."""


@dataclass
class QueryResult:
    job_id: str | None
    estimated_bytes: int
    billed_bytes: int
    job: bigquery.QueryJob | None


_client: bigquery.Client | None = None


def client() -> bigquery.Client:
    global _client
    if _client is None:
        _client = bigquery.Client(project=config.project_id(), location=config.LOCATION)
    return _client


def _labels(labels: dict[str, str]) -> dict[str, str]:
    return {k: _LABEL_OK.sub("_", v.lower())[:63] for k, v in labels.items()}


def _params(params: dict[str, Any] | None) -> list[bigquery.ScalarQueryParameter]:
    out = []
    for name, value in (params or {}).items():
        if isinstance(value, bool):
            kind = "BOOL"
        elif isinstance(value, int):
            kind = "INT64"
        elif isinstance(value, float):
            kind = "FLOAT64"
        else:
            kind = "STRING"
        out.append(bigquery.ScalarQueryParameter(name, kind, value))
    return out


def estimate(sql: str, params: dict[str, Any] | None = None) -> int:
    cfg = bigquery.QueryJobConfig(
        dry_run=True, use_query_cache=False, query_parameters=_params(params)
    )
    job = client().query(sql, job_config=cfg)
    return int(job.total_bytes_processed or 0)


def month_to_date_billed() -> int:
    """Bytes billed by query jobs in this project since the 1st of the month (UTC)."""
    sql = f"""
        SELECT IFNULL(SUM(total_bytes_billed), 0) AS billed
        FROM `region-{config.LOCATION.lower()}`.INFORMATION_SCHEMA.JOBS_BY_PROJECT
        WHERE creation_time >= TIMESTAMP_TRUNC(CURRENT_TIMESTAMP(), MONTH)
          AND job_type = 'QUERY'
          AND statement_type != 'SCRIPT'
    """
    cfg = bigquery.QueryJobConfig(maximum_bytes_billed=100 * 1024 * 1024)
    rows = list(client().query(sql, job_config=cfg).result())
    return int(rows[0]["billed"])


def run(
    sql: str,
    *,
    phase: str,
    component: str,
    params: dict[str, Any] | None = None,
    max_gb: float | None = None,
    destination: str | None = None,
    write_disposition: str = "WRITE_TRUNCATE",
    time_partitioning: bigquery.TimePartitioning | None = None,
    clustering: list[str] | None = None,
    dry_run_only: bool = False,
) -> QueryResult:
    cap_gb = max_gb if max_gb is not None else config.DEFAULT_QUERY_CAP_GB
    est = estimate(sql, params)
    log.info("%s/%s: dry run %.2f GB (cap %.0f GB)", phase, component, est / config.GB, cap_gb)
    if est > cap_gb * config.GB:
        raise BudgetError(f"{component}: would scan {est / config.GB:.1f} GB, cap is {cap_gb} GB")
    if dry_run_only:
        return QueryResult(None, est, 0, None)

    mtd = month_to_date_billed()
    budget = config.MONTHLY_BUDGET_GB * config.GB
    if mtd + est > budget:
        raise BudgetError(
            f"{component}: month-to-date {mtd / config.GB:.1f} GB + {est / config.GB:.1f} GB "
            f"would pass the {config.MONTHLY_BUDGET_GB:.0f} GB monthly budget"
        )

    # BigQuery bills a 10 MB minimum per table referenced, so the hard cap needs some slack.
    hard_cap = int(max(est * 1.05, 50 * 1024 * 1024))
    cfg = bigquery.QueryJobConfig(
        maximum_bytes_billed=hard_cap,
        labels=_labels({"phase": phase, "component": component}),
        query_parameters=_params(params),
    )
    if destination:
        cfg.destination = destination
        cfg.write_disposition = write_disposition
        if time_partitioning:
            cfg.time_partitioning = time_partitioning
        if clustering:
            cfg.clustering_fields = clustering
    job = client().query(sql, job_config=cfg)
    job.result()
    billed = int(job.total_bytes_billed or 0)
    log.info("%s/%s: billed %.2f GB, job %s", phase, component, billed / config.GB, job.job_id)
    return QueryResult(job.job_id, est, billed, job)


def query_df(sql: str, *, phase: str, component: str, max_gb: float | None = None, **kw: Any):
    """Run a small query and return a pandas DataFrame."""
    res = run(sql, phase=phase, component=component, max_gb=max_gb, **kw)
    assert res.job is not None
    return res.job.to_dataframe()


def ensure_dataset(name: str, description: str = "") -> None:
    ds = bigquery.Dataset(f"{config.project_id()}.{name}")
    ds.location = config.LOCATION
    ds.description = description
    client().create_dataset(ds, exists_ok=True)
