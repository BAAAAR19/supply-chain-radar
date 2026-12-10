"""Version a trained model in GCS: gs://<bucket>/models/<version>/ and the MLflow store.

    python -m ml.publish v1

Refuses to overwrite an existing version, so a published model never changes under a version id.
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

import google.cloud.storage as storage

from ml.export import bucket_name, ensure_bucket

log = logging.getLogger(__name__)
ARTIFACTS = Path("artifacts/model")


def publish(version: str, force: bool = False) -> str:
    ensure_bucket()
    bucket = storage.Client().bucket(bucket_name())
    prefix = f"models/{version}/"
    if not force and any(True for _ in bucket.list_blobs(prefix=prefix, max_results=1)):
        raise SystemExit(f"gs://{bucket.name}/{prefix} already exists; pass --force to replace")
    src = ARTIFACTS / version
    files = sorted(p for p in src.iterdir() if p.is_file())
    for f in files:
        bucket.blob(prefix + f.name).upload_from_filename(str(f))
    for extra in [
        Path("results/validation.json"),
        Path("results/test.json"),
        Path("mlruns/mlflow.db"),
    ]:
        if extra.exists():
            bucket.blob(prefix + "run/" + extra.name).upload_from_filename(str(extra))
    log.info("published %d files to gs://%s/%s", len(files), bucket.name, prefix)
    return f"gs://{bucket.name}/{prefix}"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("version")
    p.add_argument("--force", action="store_true")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO)
    print(publish(args.version, args.force))


if __name__ == "__main__":
    main()
