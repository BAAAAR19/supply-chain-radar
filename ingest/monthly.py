"""Monthly ingest (Cloud Run job `radar-ingest`): refresh what changed since last month.

- OSV export and the release metadata are reloaded in full (small or cheap).
- One new downloads sample (first Sunday of the previous month).
- The previous month of GH Archive activity, if GH Archive looks complete for it.
Every step goes through the same byte caps and monthly budget as the backfill.
"""

from __future__ import annotations

import logging
import subprocess
from datetime import date

import pandas as pd

from ingest.run import main as run_main

log = logging.getLogger(__name__)


def previous_month(today: date | None = None) -> str:
    t = pd.Timestamp(today or date.today())
    return (t.to_period("M") - 1).strftime("%Y-%m")


def _run(*args: str) -> None:
    import sys

    argv = sys.argv
    sys.argv = ["ingest.run", *args]
    try:
        run_main()
    finally:
        sys.argv = argv


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    month = previous_month()
    subprocess.run(
        [
            "gcloud",
            "storage",
            "cp",
            "gs://osv-vulnerabilities/PyPI/all.zip",
            "data/osv/pypi_all.zip",
            "--quiet",
        ],
        check=True,
    )
    subprocess.run(["python", "-m", "ingest.osv"], check=True)
    _run("--table", "pypi_releases")
    _run("--table", "pypi_downloads_monthly", "--month", month)
    _run("--table", "gh_actor_monthly", "--month", month)
    _run("--table", "gh_activity_monthly", "--month", month)
    log.info("monthly ingest done for %s", month)


if __name__ == "__main__":
    main()
