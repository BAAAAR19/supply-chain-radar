"""Feature families. The model sees exactly FEATURES; the fallback model drops GH_ARCHIVE."""

from __future__ import annotations

POPULARITY = ["downloads_3m", "downloads_6m", "downloads_12m", "growth_6m", "popularity_pct"]
RELEASES = [
    "package_age_days",
    "days_since_last_release",
    "n_releases",
    "releases_12m",
    "median_release_gap_days",
    "n_major_versions",
    "latest_major_version",
    "prerelease_share",
]
MAINTAINERS = [
    "n_maintainer_identities",
    "new_identities_12m",
    "maintainer_change_12m",
    "maintainer_unknown",
]
# repo_mapped and repo_confidence are left out on purpose: they come from a static 2025 map,
# so they would leak whether a package later gained a repository link.
GH_ARCHIVE = [
    "has_repo",
    "pushes_12m",
    "pr_events_12m",
    "issue_events_12m",
    "events_12m",
    "contributors_12m",
    "pushers_12m",
    "top_contributor_push_share",
    "months_since_last_push",
]
GRAPH = ["direct_dependents", "transitive_dependents", "pagerank", "n_dependencies", "depth"]
HISTORY = [
    "n_advisories_before",
    "advisories_12m",
    "days_since_last_advisory",
    "max_severity_before",
]
PACKAGING = [
    "has_platform_wheel",
    "has_wheel",
    "has_license",
    "declares_python_versions",
    "supports_current_python",
    "has_requires_python",
]

FAMILIES: dict[str, list[str]] = {
    "popularity": POPULARITY,
    "releases": RELEASES,
    "maintainers": MAINTAINERS,
    "gh_archive": GH_ARCHIVE,
    "graph": GRAPH,
    "history": HISTORY,
    "packaging": PACKAGING,
}
FEATURES: list[str] = [f for fam in FAMILIES.values() for f in fam]
FALLBACK_FEATURES: list[str] = [f for f in FEATURES if f not in GH_ARCHIVE]

# Human-readable reasons for the risk report.
DESCRIPTIONS: dict[str, str] = {
    "downloads_3m": "downloads in the last 3 months",
    "downloads_6m": "downloads in the last 6 months",
    "downloads_12m": "downloads in the last 12 months",
    "growth_6m": "download growth over 6 months",
    "popularity_pct": "popularity rank",
    "package_age_days": "package age",
    "days_since_last_release": "days since the last release",
    "n_releases": "number of releases",
    "releases_12m": "releases in the last 12 months",
    "median_release_gap_days": "typical gap between releases",
    "n_major_versions": "number of major versions",
    "latest_major_version": "current major version",
    "prerelease_share": "share of pre-releases",
    "n_maintainer_identities": "number of maintainer identities",
    "new_identities_12m": "new maintainer identities in 12 months",
    "maintainer_change_12m": "maintainer changed in the last 12 months",
    "maintainer_unknown": "no maintainer listed",
    "has_repo": "active GitHub repository",
    "pushes_12m": "pushes in the last 12 months",
    "pr_events_12m": "pull-request activity in 12 months",
    "issue_events_12m": "issue activity in 12 months",
    "events_12m": "GitHub events in 12 months",
    "contributors_12m": "contributors in 12 months",
    "pushers_12m": "people pushing code in 12 months",
    "top_contributor_push_share": "share of pushes by the top contributor",
    "months_since_last_push": "months since the last push",
    "direct_dependents": "packages that depend on it directly",
    "transitive_dependents": "packages that depend on it at any depth",
    "pagerank": "centrality in the dependency graph",
    "n_dependencies": "number of its own dependencies",
    "depth": "depth of its own dependency tree",
    "n_advisories_before": "past security advisories",
    "advisories_12m": "advisories in the last 12 months",
    "days_since_last_advisory": "days since the last advisory",
    "max_severity_before": "worst past advisory severity",
    "has_platform_wheel": "ships compiled extensions",
    "has_wheel": "publishes wheels",
    "has_license": "declares a licence",
    "declares_python_versions": "declares supported Python versions",
    "supports_current_python": "supports the current Python release",
    "has_requires_python": "declares requires-python",
}
