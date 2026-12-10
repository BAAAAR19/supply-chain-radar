import asyncio
import time

import httpx
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from serving import app as app_module
from serving.requirements import parse_requirements
from serving.resolver import Resolver, _paths
from serving.score import popularity_tier, risk_tier, top_reasons
from serving.store import ScoreStore


def _vk(name, version):
    return {"versionKey": {"system": "PYPI", "name": name, "version": version}}


GRAPHS = {
    ("flask", "3.0.0"): {
        "nodes": [
            {**_vk("Flask", "3.0.0"), "relation": "SELF"},
            {**_vk("Werkzeug", "3.0.1"), "relation": "DIRECT"},
            {**_vk("MarkupSafe", "2.1.3"), "relation": "INDIRECT"},
            {**_vk("Jinja2", "3.1.2"), "relation": "DIRECT"},
        ],
        "edges": [
            {"fromNode": 0, "toNode": 1},
            {"fromNode": 1, "toNode": 2},
            {"fromNode": 0, "toNode": 3},
            {"fromNode": 3, "toNode": 2},
        ],
    },
    ("jinja2", "3.1.2"): {
        "nodes": [
            {**_vk("Jinja2", "3.1.2"), "relation": "SELF"},
            {**_vk("MarkupSafe", "2.1.3"), "relation": "DIRECT"},
        ],
        "edges": [{"fromNode": 0, "toNode": 1}],
    },
}


def _handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path.endswith(":dependencies"):
        parts = path.split("/")
        name, version = parts[-3], parts[-1].split(":")[0]
        g = GRAPHS.get((name.lower(), version))
        return httpx.Response(200, json=g) if g else httpx.Response(404, json={})
    name = path.split("/")[-1].lower()
    if name in {"flask", "jinja2"}:
        v = "3.0.0" if name == "flask" else "3.1.2"
        return httpx.Response(200, json={"versions": [{**_vk(name, v), "isDefault": True}]})
    return httpx.Response(404, json={})


def _resolver() -> Resolver:
    return Resolver(client=httpx.AsyncClient(transport=httpx.MockTransport(_handler)))


def test_paths_are_shortest():
    out = {p: path for p, _, path in _paths(GRAPHS[("flask", "3.0.0")], "flask")}
    assert out["markupsafe"] == ["flask", "werkzeug", "markupsafe"]
    assert out["jinja2"] == ["flask", "jinja2"]


def test_resolve_merges_and_marks_direct():
    reqs = parse_requirements("flask\njinja2==3.1.2\nnot-on-pypi==1.0\n").requirements
    res = asyncio.run(_resolver().resolve(reqs))
    assert set(res.nodes) == {"flask", "werkzeug", "markupsafe", "jinja2", "not-on-pypi"}
    assert res.nodes["jinja2"].direct and res.nodes["flask"].direct
    assert res.nodes["markupsafe"].path == ["jinja2", "markupsafe"]  # shortest across trees
    assert any("not-on-pypi" in w for w in res.warnings)


@pytest.fixture()
def client(monkeypatch):
    store = ScoreStore(
        by_package={
            "flask": {
                "package": "flask",
                "score": 0.2,
                "probability": 0.03,
                "risk_pct": 0.995,
                "risk_tier": "top 1%",
                "popularity_tier": "top 1% by downloads",
                "reasons": np.array(["past security advisories: 3"]),
                "transitive_dependents": 12000,
                "degraded": True,
            },
            "markupsafe": {
                "package": "markupsafe",
                "score": 0.01,
                "probability": 0.002,
                "risk_pct": 0.4,
                "risk_tier": "lower",
                "popularity_tier": "top 1% by downloads",
                "reasons": [],
                "transitive_dependents": float("nan"),
                "degraded": True,
            },
        },
        scored_at="2026-11-30",
        universe_size=2,
    )
    monkeypatch.setattr(ScoreStore, "load", classmethod(lambda cls, path=None: store))
    monkeypatch.setattr(app_module, "Resolver", _resolver)
    with TestClient(app_module.app) as c:
        yield c


def test_report_end_to_end(client):
    r = client.post("/api/report", json={"requirements": "flask\n-r other.txt\n./local\n"})
    assert r.status_code == 200
    d = r.json()
    assert d["packages"][0]["package"] == "flask"
    assert d["packages"][0]["reasons"] == ["past security advisories: 3"]
    assert d["summary"].startswith("1 of your 4 packages are in the top 1% risk tier")
    assert d["degraded"] is True
    assert d["warnings"] and d["rejected"]
    mk = next(p for p in d["packages"] if p["package"] == "markupsafe")
    assert mk["transitive_dependents"] is None  # NaN is not valid JSON
    assert client.get("/").status_code == 200
    assert client.get("/healthz").json()["scored_packages"] == 2


def test_fifty_dependency_file_is_fast(client):
    text = "\n".join(["flask", "jinja2==3.1.2"] + [f"pkg{i}" for i in range(48)])
    t0 = time.perf_counter()
    r = client.post("/api/report", json={"requirements": text})
    assert r.status_code == 200 and r.json()["direct"] == 50
    assert time.perf_counter() - t0 < 3.0


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(app_module, "RATE_LIMIT", 2)
    app_module._hits.clear()
    codes = [
        client.post("/api/report", json={"requirements": "flask"}).status_code for _ in range(3)
    ]
    assert codes == [200, 200, 429]
    app_module._hits.clear()


def test_tiers_and_reasons():
    assert risk_tier(0.995) == "top 1%" and risk_tier(0.5) == "lower"
    assert popularity_tier(0.95) == "top 10% by downloads"
    X = pd.DataFrame({"n_advisories_before": [3.0], "pushes_12m": [0.0], "has_repo": [1.0]})
    contrib = np.array([[0.5, -0.2, 0.1]])
    reasons = top_reasons(contrib, X, list(X.columns))
    assert reasons == [["past security advisories: 3", "active GitHub repository: yes"]]


def test_probability_cap_ignores_thin_top_steps():
    from serving.score import probability_cap

    cal = {"x": [0.0, 0.9, 0.999, 0.9999, 1.0], "y": [0.0, 0.001, 0.3, 0.7, 1.0]}
    assert abs(probability_cap(cal) - 0.3) < 1e-9


def test_tree_from_declared_requirements_when_unresolved():
    """deps.dev knows the release but has no resolved graph yet: build it from :requirements."""

    def req(*deps):
        return {
            "pypi": {"dependencies": [{"projectName": n, "environmentMarker": m} for n, m in deps]}
        }

    declared = {
        "django/versions/6.1.4": req(
            ("asgiref", ""), ("sqlparse", ""), ("argon2-cffi", 'extra == "argon2"')
        ),
        "asgiref/versions/3.9.1": req(("typing_extensions", 'python_version < "3.11"')),
        "sqlparse/versions/0.5.3": req(),
        "typing-extensions/versions/4.15.0": req(),
    }
    defaults = {"asgiref": "3.9.1", "sqlparse": "0.5.3", "typing-extensions": "4.15.0"}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.split("/packages/", 1)[1]
        if path.endswith(":dependencies"):
            return httpx.Response(404, text="dependencies not found")
        if path.endswith(":requirements"):
            key = path.removesuffix(":requirements")
            return (
                httpx.Response(200, json=declared[key]) if key in declared else httpx.Response(404)
            )
        if path in defaults:
            return httpx.Response(
                200,
                json={"versions": [{"versionKey": {"version": defaults[path]}, "isDefault": True}]},
            )
        return httpx.Response(404)

    r = Resolver(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    res = asyncio.run(r.resolve(parse_requirements("Django==6.1.4").requirements))
    assert set(res.nodes) == {"django", "asgiref", "sqlparse", "typing-extensions"}
    assert "argon2-cffi" not in res.nodes  # extras are skipped
    assert res.nodes["typing-extensions"].path == ["django", "asgiref", "typing-extensions"]
    assert res.nodes["asgiref"].version == "3.9.1"
    assert any("declared requirements" in w for w in res.warnings)
    assert not any("unavailable" in w for w in res.warnings)


def test_reference_percentile_matches_calibration_universe(monkeypatch):
    from serving import score

    monkeypatch.setattr(score, "REFERENCE_UNIVERSE", 4)
    raw = np.array([0.9, 0.5, 0.1, 0.3, 0.05, 0.95])
    downloads = np.array([100, 90, 80, 70, 1, 2])  # the last two are outside the top 4
    pct = score.reference_percentile(raw, downloads)
    assert pct[0] == 0.875  # highest of the reference four
    assert pct[5] == 1.0  # above every reference score
    assert pct[4] == 0.0  # below every reference score
