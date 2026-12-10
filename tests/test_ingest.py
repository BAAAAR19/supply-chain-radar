from datetime import date

import pandas as pd
import pytest

from common.names import github_repo, normalize
from ingest.osv import advisory_groups, flatten
from ingest.repo_map import build, score
from ingest.run import first_sunday, month_range


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Django", "django"),
        ("zope.interface", "zope-interface"),
        ("Foo__Bar..baz", "foo-bar-baz"),
        ("typing_extensions", "typing-extensions"),
        ("A-_.B", "a-b"),
    ],
)
def test_pep503(raw, expected):
    assert normalize(raw) == expected


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://github.com/psf/requests", "psf/requests"),
        ("https://github.com/psf/requests.git", "psf/requests"),
        ("http://www.github.com/Pallets/Flask/", "pallets/flask"),
        ("git+https://github.com/org/repo.git@v1.0", "org/repo"),
        ("git@github.com:org/repo.git", "org/repo"),
        ("https://github.com/org/repo/issues", "org/repo"),
        ("https://github.com/org/repo#readme", "org/repo"),
        ("https://github.com/sponsors/someone", None),
        ("https://gitlab.com/org/repo", None),
        ("https://example.com", None),
        (None, None),
        ("", None),
    ],
)
def test_github_repo(url, expected):
    assert github_repo(url) == expected


def test_first_sunday():
    assert first_sunday(2023, 6) == date(2023, 6, 4)
    assert first_sunday(2024, 9) == date(2024, 9, 1)  # the 1st is itself a Sunday
    assert first_sunday(2019, 1).weekday() == 6


def test_month_range():
    assert month_range("2019-11", "2020-02") == ["2019-11", "2019-12", "2020-01", "2020-02"]


def _entry(id_, aliases, published, pkg="Foo_Bar", withdrawn=None, nvd=None, sev=None):
    e = {
        "id": id_,
        "aliases": aliases,
        "published": published,
        "modified": published,
        "affected": [{"package": {"ecosystem": "PyPI", "name": pkg}}],
        "database_specific": {},
    }
    if withdrawn:
        e["withdrawn"] = withdrawn
    if nvd:
        e["database_specific"]["nvd_published_at"] = nvd
    if sev:
        e["database_specific"]["severity"] = sev
    return e


def test_osv_alias_groups_take_earliest_date():
    entries = [
        _entry("GHSA-aaaa", ["CVE-2021-1"], "2021-06-01T00:00:00Z", sev="HIGH"),
        _entry("PYSEC-2021-9", ["CVE-2021-1"], "2021-03-01T00:00:00Z"),
        _entry("GHSA-bbbb", [], "2022-01-01T00:00:00Z", nvd="2021-12-01T00:00:00Z"),
    ]
    df, mal = flatten(entries)
    groups = advisory_groups(df)
    assert len(groups) == 2
    first = groups.sort_values("first_seen").iloc[0]
    assert first["first_seen"] == pd.Timestamp("2021-03-01", tz="UTC")
    assert first["max_severity"] == "HIGH"
    assert set(groups["package"]) == {"foo-bar"}
    second = groups.sort_values("first_seen").iloc[1]
    assert second["first_seen"] == pd.Timestamp("2021-12-01", tz="UTC")  # nvd date is earlier
    assert mal.empty


def test_osv_drops_withdrawn_and_splits_malicious():
    entries = [
        _entry("GHSA-cccc", [], "2021-01-01T00:00:00Z", withdrawn="2021-02-01T00:00:00Z"),
        _entry("MAL-2024-1", [], "2024-01-01T00:00:00Z", pkg="evil"),
    ]
    df, mal = flatten(entries)
    assert df.empty
    assert list(mal["package"]) == ["evil"]


def test_repo_map_prefers_labelled_source_over_docs():
    cands = pd.DataFrame(
        [
            ("pkg", "pypi_project_url", "Documentation, https://github.com/org/docs"),
            ("pkg", "pypi_project_url", "Source, https://github.com/org/pkg"),
            ("pkg", "pypi_home_page", "https://github.com/org/other"),
            ("two", "depsdev_unknown", "https://github.com/a/two"),
            ("two", "pypi_home_page", "https://github.com/b/two"),
        ],
        columns=["package", "source", "label_url"],
    )
    out = build(cands).set_index("package")
    assert out.loc["pkg", "repo"] == "org/pkg"
    assert out.loc["two", "repo"] == "a/two"
    assert score("pypi_project_url", "Funding") == 0
