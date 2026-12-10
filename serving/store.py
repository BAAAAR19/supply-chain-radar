"""Scores loaded into memory at startup: no BigQuery query per request."""

from __future__ import annotations

import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

log = logging.getLogger(__name__)
DEFAULT_PATH = "artifacts/serving/package_risk.parquet"


@dataclass
class ScoreStore:
    by_package: dict[str, dict[str, Any]]
    scored_at: str | None
    universe_size: int

    @classmethod
    def load(cls, path: str | None = None) -> ScoreStore:
        path = path or os.environ.get("SCORES_PATH", DEFAULT_PATH)
        local = _fetch(path)
        if local is None or not local.exists():
            log.warning("no scores at %s; every package will show as not scored", path)
            return cls({}, None, 0)
        df = pd.read_parquet(local)
        records = df.to_dict(orient="records")
        by: dict[str, dict[str, Any]] = {
            str(r["package"]): {str(k): v for k, v in r.items()} for r in records
        }
        scored_at = str(df["scored_at"].max()) if "scored_at" in df and len(df) else None
        log.info("loaded %d scores from %s", len(by), path)
        return cls(by, scored_at, len(by))

    def get(self, package: str) -> dict[str, Any] | None:
        return self.by_package.get(package)


def _fetch(path: str) -> Path | None:
    if not path.startswith("gs://"):
        return Path(path)
    import google.cloud.storage as storage

    bucket, _, blob = path[5:].partition("/")
    dest = Path(tempfile.gettempdir()) / "package_risk.parquet"
    storage.Client().bucket(bucket).blob(blob).download_to_filename(str(dest))
    return dest
