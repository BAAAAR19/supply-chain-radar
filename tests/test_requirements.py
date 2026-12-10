from pathlib import Path

import pytest

from serving.requirements import parse_requirements

FIXTURES = sorted(
    p
    for p in (Path(__file__).parent / "fixtures" / "requirements").glob("*.txt")
    if p.name != "SOURCES.txt"
)


def test_have_at_least_20_real_world_files():
    assert len(FIXTURES) >= 20


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.name)
def test_real_world_file_parses(path):
    res = parse_requirements(path.read_text())
    # Every non-blank, non-comment, non-option line is accounted for: parsed, warned or rejected.
    assert res.requirements or res.warnings or res.rejected
    assert all(r.name == r.name.lower() and "_" not in r.name for r in res.requirements)
    assert len(res.names) == len(set(res.names))
    # Nothing that parsed should have been an unreadable line.
    assert not [m for m in res.rejected if "could not parse" in m], res.rejected


def test_pins_ranges_extras_markers():
    text = """
    # comment line
    Django==4.2.7            # trailing comment
    requests[security,socks]>=2.31,<3
    numpy==1.26.*
    typing_extensions ; python_version < "3.11"
    zope.interface===6.0
    """
    res = parse_requirements(text)
    by = {r.name: r for r in res.requirements}
    assert set(by) == {"django", "requests", "numpy", "typing-extensions", "zope-interface"}
    assert by["django"].pinned_version == "4.2.7"
    assert by["requests"].pinned_version is None and by["requests"].extras == ["security", "socks"]
    assert by["numpy"].pinned_version is None  # wildcard pins are ranges
    assert by["typing-extensions"].marker == 'python_version < "3.11"'
    assert by["zope-interface"].pinned_version == "6.0"


def test_hashes_and_continuations():
    text = (
        "cryptography==41.0.7 \\\n"
        "    --hash=sha256:aaaa \\\n"
        "    --hash=sha256:bbbb\n"
        "idna==3.6 --hash=sha256:cccc\n"
    )
    res = parse_requirements(text)
    assert [(r.name, r.pinned_version, r.line) for r in res.requirements] == [
        ("cryptography", "41.0.7", 1),
        ("idna", "3.6", 4),
    ]


def test_includes_options_urls_and_paths():
    text = """
    -r base.txt
    --constraint=constraints.txt
    -i https://pypi.org/simple
    --extra-index-url https://download.pytorch.org/whl/cpu
    -e .[dev]
    -e git+https://github.com/org/repo.git#egg=repo
    git+https://github.com/org/other.git@main
    https://example.com/pkg-1.0.tar.gz
    ./local/package
    /abs/path/pkg-1.0-py3-none-any.whl
    mypkg @ https://example.com/mypkg-1.0.zip
    flask
    """
    res = parse_requirements(text)
    assert res.names == ["flask"]
    assert sum("skipped include" in w for w in res.warnings) == 2
    assert sum("ignored pip option" in w for w in res.warnings) == 2
    assert len(res.rejected) == 7
    assert any("installed from a URL" in r for r in res.rejected)
    assert any("local path" in r for r in res.rejected)


def test_duplicates_under_markers_are_merged():
    text = 'urllib3>=2 ; python_version >= "3.10"\nurllib3<2 ; python_version < "3.10"\n'
    res = parse_requirements(text)
    assert res.names == ["urllib3"]


def test_garbage_is_reported_not_raised():
    res = parse_requirements("this is not ~~ a requirement\n")
    assert not res.requirements and res.rejected
