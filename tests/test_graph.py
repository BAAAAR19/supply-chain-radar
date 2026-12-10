import random

import networkx as nx
import pandas as pd

from graph import metrics
from graph.metrics import compute_metrics


def _exact_dependents(edges: pd.DataFrame, nodes: list[str]) -> dict[str, int]:
    g = nx.DiGraph()
    g.add_nodes_from(nodes)
    g.add_edges_from(edges.itertuples(index=False))
    return {n: len(nx.ancestors(g, n)) for n in nodes}


def test_small_graph_exact():
    # a -> b -> c, d -> c, and a cycle e <-> f that depends on a
    edges = pd.DataFrame(
        [("a", "b"), ("b", "c"), ("d", "c"), ("e", "f"), ("f", "e"), ("e", "a")],
        columns=["package", "dependency"],
    )
    nodes = list("abcdef")
    m = compute_metrics(edges, nodes).set_index("package")
    assert m.loc["c", "direct_dependents"] == 2
    assert m.loc["c", "transitive_dependents"] == 5  # a, b, d, e, f
    assert m.loc["a", "transitive_dependents"] == 2  # e, f
    assert m.loc["e", "transitive_dependents"] == 1  # f (cycle partner)
    assert m.loc["a", "depth"] == 2
    assert m.loc["c", "depth"] == 0
    assert m.loc["a", "n_dependencies"] == 1
    assert m["transitive_exact"].all()
    assert m.loc["c", "pagerank"] > m.loc["d", "pagerank"]


def test_hll_estimate_close_to_exact(monkeypatch):
    # Force sketches early so the HyperLogLog path is exercised on a test-sized graph.
    monkeypatch.setattr(metrics, "EXACT_LIMIT", 50)
    rng = random.Random(0)
    n = 3000
    nodes = [f"p{i}" for i in range(n)]
    # Random DAG: each node depends on up to 3 lower-numbered nodes, so low ids are popular.
    rows = []
    for i in range(1, n):
        for _ in range(rng.randint(0, 3)):
            j = int(rng.random() ** 3 * i)
            rows.append((f"p{i}", f"p{j}"))
    edges = pd.DataFrame(rows, columns=["package", "dependency"]).drop_duplicates()
    m = compute_metrics(edges, nodes).set_index("package")
    truth = _exact_dependents(edges, nodes)
    big = [k for k, v in truth.items() if v > 300]
    assert big, "test graph should have some large dependents sets"
    errs = [abs(m.loc[k, "transitive_dependents"] - truth[k]) / truth[k] for k in big]
    assert max(errs) < 0.12
    assert sum(errs) / len(errs) < 0.04
    small = [k for k, v in truth.items() if v <= 40]
    assert all(m.loc[k, "transitive_dependents"] == truth[k] for k in small)
