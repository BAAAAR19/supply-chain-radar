"""Copy a small, fixed sample of packages into raw_fixture / graph_fixture for CI dbt builds.

The sample is every package whose name hashes into 1 of 300 buckets, plus the canary package,
plus everything those packages map to (repos, advisories). Clustering on `package` keeps the
copy cheap. Run once, or whenever the raw schema changes.
"""

from __future__ import annotations

import logging

from common import bq, config

log = logging.getLogger(__name__)
SAMPLE = "MOD(ABS(FARM_FINGERPRINT(package)), 300) = 0 OR package = 'requests'"


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    p, raw = config.project_id(), config.RAW
    bq.ensure_dataset("raw_fixture", "Small sample of raw for CI dbt builds.")
    bq.ensure_dataset("graph_fixture", "Small sample of graph metrics for CI dbt builds.")
    simple = ["pypi_releases", "pypi_downloads_monthly", "osv_pypi", "pkg_repo_map"]
    copies = {f"raw_fixture.{t}": f"SELECT * FROM `{p}.{raw}.{t}` WHERE {SAMPLE}" for t in simple}
    copies |= {
        "raw_fixture.gh_repo_ids": f"""SELECT * FROM `{p}.{raw}.gh_repo_ids` WHERE repo_name IN
            (SELECT repo FROM `{p}.{raw}.pkg_repo_map` WHERE {SAMPLE})""",
        "raw_fixture.gh_actor_monthly": f"""SELECT * FROM `{p}.{raw}.gh_actor_monthly`
            WHERE repo_id IN (SELECT repo_id FROM `{p}.{raw}.gh_repo_ids` WHERE repo_name IN
            (SELECT repo FROM `{p}.{raw}.pkg_repo_map` WHERE {SAMPLE}))""",
        "raw_fixture.gh_activity_monthly": f"""SELECT * FROM `{p}.{raw}.gh_activity_monthly`
            WHERE repo_id IN (SELECT repo_id FROM `{p}.{raw}.gh_repo_ids` WHERE repo_name IN
            (SELECT repo FROM `{p}.{raw}.pkg_repo_map` WHERE {SAMPLE}))""",
        "graph_fixture.node_metrics": f"SELECT * FROM `{p}.graph.node_metrics` WHERE {SAMPLE}",
    }
    for dest, sql in copies.items():
        bq.run(
            sql, phase="ci", component=dest.replace(".", "_"), max_gb=15, destination=f"{p}.{dest}"
        )
        log.info("built %s", dest)


if __name__ == "__main__":
    main()
