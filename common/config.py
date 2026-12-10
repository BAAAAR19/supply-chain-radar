"""Project-wide settings. Everything can be overridden with environment variables."""

from __future__ import annotations

import os
import subprocess
from functools import lru_cache

GB = 1_000_000_000


@lru_cache(maxsize=1)
def project_id() -> str:
    env = os.environ.get("RADAR_PROJECT")
    if env:
        return env
    out = subprocess.run(
        ["gcloud", "config", "get-value", "project"], capture_output=True, text=True, check=False
    )
    value = out.stdout.strip()
    if not value:
        raise RuntimeError("Set RADAR_PROJECT or run `gcloud config set project <id>`.")
    return value


LOCATION = os.environ.get("RADAR_LOCATION", "US")

# Datasets the project owns.
RAW = os.environ.get("RADAR_RAW_DATASET", "raw")
MARTS = os.environ.get("RADAR_MARTS_DATASET", "marts")
SERVING = os.environ.get("RADAR_SERVING_DATASET", "serving")
STREAM = os.environ.get("RADAR_STREAM_DATASET", "stream")

# Cost guardrails (decimal GB, matching what BigQuery bills on).
# The free on-demand allowance is 1 TiB (~1,099 GB) per month. The default budget leaves headroom.
MONTHLY_BUDGET_GB = float(os.environ.get("RADAR_MONTHLY_BUDGET_GB", "950"))
DEFAULT_QUERY_CAP_GB = float(os.environ.get("RADAR_QUERY_CAP_GB", "20"))

# Public sources.
PYPI_DOWNLOADS = "bigquery-public-data.pypi.file_downloads"
PYPI_METADATA = "bigquery-public-data.pypi.distribution_metadata"
GH_ARCHIVE_MONTH = "githubarchive.month"
DEPSDEV = "bigquery-public-data.deps_dev_v1"

# The last month any training or evaluation feature may read (see DECISIONS.md, 2026-12-10).
HISTORY_END_MONTH = "2025-06"
