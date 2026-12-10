"""Build raw.pkg_repo_map: one GitHub repository per PyPI package, highest confidence wins.

Candidates come from deps.dev's package-to-project table and from PyPI metadata (home_page and
labelled project_urls). URL normalisation happens here in Python, where it is unit-tested.
"""

from __future__ import annotations

import logging

import pandas as pd

from common import bq, config
from common.names import github_repo

log = logging.getLogger(__name__)

SOURCE_LABELS = {
    "source",
    "source code",
    "sourcecode",
    "repository",
    "code",
    "github",
    "git",
    "repo",
    "source repository",
    "github repository",
    "homepage",
    "home",
    "home page",
}
BAD_LABELS = {
    "documentation",
    "docs",
    "funding",
    "donate",
    "sponsor",
    "changelog",
    "changes",
    "release notes",
    "chat",
    "discord",
    "twitter",
}


def score(source: str, label: str | None) -> int:
    """Confidence: 4 = deps.dev attested/provenance, 3 = deps.dev or labelled source URL,
    2 = home page, 1 = any other GitHub URL in project_urls (issues trackers, etc.)."""
    if source.startswith("depsdev_"):
        return 4 if any(k in source for k in ("slsa", "attest")) else 3
    if source == "pypi_home_page":
        return 2
    lab = (label or "").strip().lower()
    if lab in BAD_LABELS:
        return 0
    if lab in SOURCE_LABELS:
        return 3
    return 1


def split_label(source: str, value: str) -> tuple[str | None, str]:
    if source == "pypi_project_url" and ", " in value:
        lab, url = value.split(", ", 1)
        return lab, url
    return None, value


def build(candidates: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for pkg, source, value in candidates[["package", "source", "label_url"]].itertuples(
        index=False
    ):
        label, url = split_label(source, value)
        repo = github_repo(url)
        if not repo:
            continue
        s = score(source, label)
        if s <= 0:
            continue
        rows.append((pkg, repo, source, s))
    df = pd.DataFrame(rows, columns=["package", "repo", "source", "confidence"])
    if df.empty:
        return df
    # For each package, pick the repo with the highest best-confidence, then most votes.
    agg = (
        df.groupby(["package", "repo"])
        .agg(
            confidence=("confidence", "max"),
            votes=("source", "nunique"),
            sources=("source", lambda s: ",".join(sorted(set(s)))),
        )
        .reset_index()
        .sort_values(
            ["package", "confidence", "votes", "repo"], ascending=[True, False, False, True]
        )
    )
    return agg.drop_duplicates("package", keep="first").reset_index(drop=True)


def main() -> None:
    from google.cloud import bigquery

    from ingest.run import DEPSDEV_MAP_DATE, SQL_DIR, nearest_depsdev_snapshot

    logging.basicConfig(level=logging.INFO)
    snap = nearest_depsdev_snapshot(DEPSDEV_MAP_DATE)
    sql = (
        (SQL_DIR / "pkg_repo_candidates.sql")
        .read_text()
        .format(project=config.project_id(), raw=config.RAW)
    )
    cands = bq.query_df(
        sql,
        phase="p1",
        component="pkg_repo_candidates",
        max_gb=25,
        params={"depsdev_snapshot": snap},
    )
    log.info("candidates: %d rows, deps.dev snapshot %s", len(cands), snap)
    out = build(cands)
    log.info("mapped packages: %d", len(out))
    dest = f"{config.project_id()}.{config.RAW}.pkg_repo_map"
    job_cfg = bigquery.LoadJobConfig(
        write_disposition="WRITE_TRUNCATE", clustering_fields=["package"]
    )
    bq.client().load_table_from_dataframe(out, dest, job_config=job_cfg).result()
    print(out["confidence"].value_counts().sort_index().to_string())


if __name__ == "__main__":
    main()
