"""Export marts.training_set to Parquet (BigQuery extract job, free) and record a data hash."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import google.cloud.storage as storage
import pandas as pd
from google.cloud import bigquery

from common import bq, config

log = logging.getLogger(__name__)
LOCAL = Path("data/training_set")


def bucket_name() -> str:
    return f"{config.project_id()}-radar"


def ensure_bucket() -> storage.Bucket:
    client = storage.Client(project=config.project_id())
    b = client.lookup_bucket(bucket_name())
    if b is None:
        b = client.bucket(bucket_name())
        b.iam_configuration.uniform_bucket_level_access_enabled = True
        b.iam_configuration.public_access_prevention = "enforced"
        b = client.create_bucket(b, location="us-central1")
        log.info("created bucket gs://%s", bucket_name())
    return b


def export(
    table: str = "marts.training_set",
    prefix: str = "exports/training_set",
    local: Path = LOCAL,
) -> Path:
    ensure_bucket()
    bucket = storage.Client().bucket(bucket_name())
    # Clear earlier parts first: a smaller re-export would otherwise leave stale files behind.
    for blob in bucket.list_blobs(prefix=f"{prefix}/"):
        blob.delete()
    uri = f"gs://{bucket_name()}/{prefix}/part-*.parquet"
    cfg = bigquery.ExtractJobConfig(
        destination_format="PARQUET",
        compression="SNAPPY",
        labels={"phase": "p3", "component": "export"},
    )
    ref = f"{config.project_id()}.{table}"
    bq.client().extract_table(ref, uri, job_config=cfg, location=config.LOCATION).result()
    local.mkdir(parents=True, exist_ok=True)
    for old in local.glob("*.parquet"):
        old.unlink()
    # The Python client, not `gcloud storage cp`, which can hang on macOS.
    for blob in bucket.list_blobs(prefix=f"{prefix}/"):
        blob.download_to_filename(str(local / Path(blob.name).name))
    log.info("exported %s to %s", ref, local)
    return local


def load_local(path: Path = LOCAL) -> pd.DataFrame:
    # Only finished part files: a directory read would also pick up partial downloads.
    files = sorted(path.glob("*.parquet")) if path.is_dir() else [path]
    df = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    df["snapshot_date"] = pd.to_datetime(df["snapshot_date"]).dt.date.astype(str)
    return df.sort_values(["snapshot_date", "package"]).reset_index(drop=True)


def data_hash(df: pd.DataFrame) -> str:
    """Order-independent hash of the rows, for MLflow and the reproducibility check."""
    h = pd.util.hash_pandas_object(df.sort_values(["snapshot_date", "package"]), index=False)
    return hashlib.sha256(h.to_numpy().tobytes()).hexdigest()[:16]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    export()
    d = load_local()
    print(len(d), "rows; hash", data_hash(d))
