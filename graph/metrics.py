"""Dependency-graph metrics for one snapshot, computed in memory.

Edges point from a package to each package it depends on (u -> v means "u depends on v").

- direct_dependents: in-degree.
- transitive_dependents: how many packages can reach v. Computed over the strongly connected
  component DAG in topological order. Each component carries the set of everything upstream of
  it; small sets are exact Python sets, and once a set passes EXACT_LIMIT it becomes a
  HyperLogLog sketch (2**HLL_P registers, ~3% standard error). Sketches are freed as soon as
  every downstream component has used them, so memory stays bounded.
- pagerank: on the same edges, so rank flows to the packages everything depends on.
- n_dependencies: out-degree. depth: longest dependency chain below the package.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import networkx as nx
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components

HLL_P = 11
HLL_M = 1 << HLL_P
EXACT_LIMIT = 2048
_ALPHA = 0.7213 / (1 + 1.079 / HLL_M)
_MASK64 = np.uint64(0xFFFFFFFFFFFFFFFF)


def _splitmix64(x: np.ndarray) -> np.ndarray:
    z = (x.astype(np.uint64) + np.uint64(0x9E3779B97F4A7C15)) & _MASK64
    z = ((z ^ (z >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)) & _MASK64
    z = ((z ^ (z >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)) & _MASK64
    return z ^ (z >> np.uint64(31))


@dataclass
class _Hashes:
    reg: np.ndarray  # register index per node
    rank: np.ndarray  # rho (position of first 1-bit) per node

    @classmethod
    def for_nodes(cls, n: int) -> _Hashes:
        h = _splitmix64(np.arange(n, dtype=np.uint64))
        reg = (h >> np.uint64(64 - HLL_P)).astype(np.int64)
        rest = (h << np.uint64(HLL_P)) & _MASK64
        # rho = leading zeros of the remaining bits + 1, capped at 64 - p + 1
        rank = np.full(n, 64 - HLL_P + 1, dtype=np.uint8)
        nz = rest != 0
        lz = 63 - np.floor(np.log2(rest[nz].astype(np.float64))).astype(np.int64)
        rank[nz] = np.minimum(lz + 1, 64 - HLL_P + 1).astype(np.uint8)
        return cls(reg, rank)


def _sketch(nodes: set[int] | list[int], hashes: _Hashes) -> np.ndarray:
    s = np.zeros(HLL_M, dtype=np.uint8)
    idx = np.fromiter(nodes, dtype=np.int64)
    np.maximum.at(s, hashes.reg[idx], hashes.rank[idx])
    return s


def _estimate(s: np.ndarray) -> float:
    zeros = int((s == 0).sum())
    raw = _ALPHA * HLL_M * HLL_M / float(np.sum(np.power(2.0, -s.astype(np.float64))))
    if raw <= 2.5 * HLL_M and zeros:
        return HLL_M * np.log(HLL_M / zeros)
    return raw


def compute_metrics(edges: pd.DataFrame, nodes: list[str]) -> pd.DataFrame:
    """edges: columns `package`, `dependency` (both must be in `nodes`)."""
    index = {name: i for i, name in enumerate(nodes)}
    n = len(nodes)
    src = edges["package"].map(index).to_numpy()
    dst = edges["dependency"].map(index).to_numpy()
    keep = src != dst
    src, dst = src[keep], dst[keep]
    adj = csr_matrix((np.ones(len(src), dtype=np.int8), (src, dst)), shape=(n, n))
    adj.sum_duplicates()
    adj.data[:] = 1

    out_deg = np.asarray(adj.sum(axis=1)).ravel()
    in_deg = np.asarray(adj.sum(axis=0)).ravel()

    n_comp, comp = connected_components(adj, directed=True, connection="strong")
    members: list[list[int]] = [[] for _ in range(n_comp)]
    for node, c in enumerate(comp):
        members[c].append(node)
    cs, cd = comp[src], comp[dst]
    cross = cs != cd
    cedges = pd.DataFrame({"s": cs[cross], "d": cd[cross]}).drop_duplicates()
    succ: list[list[int]] = [[] for _ in range(n_comp)]
    pred: list[list[int]] = [[] for _ in range(n_comp)]
    for s_, d_ in cedges.itertuples(index=False):
        succ[s_].append(d_)
        pred[d_].append(s_)

    # Kahn: upstream (dependents) first, so every predecessor is done before a component.
    indeg = np.array([len(p) for p in pred])
    order: list[int] = []
    q = deque(np.flatnonzero(indeg == 0).tolist())
    while q:
        c = q.popleft()
        order.append(c)
        for d_ in succ[c]:
            indeg[d_] -= 1
            if indeg[d_] == 0:
                q.append(d_)
    assert len(order) == n_comp, "condensation must be acyclic"

    hashes = _Hashes.for_nodes(n)
    remaining = np.array([len(s) for s in succ])
    upstream: dict[int, set[int] | np.ndarray] = {}  # component -> members + everything upstream
    trans = np.zeros(n_comp, dtype=np.float64)
    exact = np.ones(n_comp, dtype=bool)

    for c in order:
        acc: set[int] | np.ndarray = set(members[c])
        for p in pred[c]:
            up = upstream[p]
            if isinstance(acc, set) and isinstance(up, set):
                acc |= up
                if len(acc) > EXACT_LIMIT:
                    acc = _sketch(acc, hashes)
            else:
                a = acc if isinstance(acc, np.ndarray) else _sketch(acc, hashes)
                b = up if isinstance(up, np.ndarray) else _sketch(up, hashes)
                acc = np.maximum(a, b)
            remaining[p] -= 1
            if remaining[p] == 0:
                del upstream[p]
        if isinstance(acc, set):
            trans[c] = len(acc) - 1
        else:
            trans[c] = max(_estimate(acc) - 1, 0.0)
            exact[c] = False
        if remaining[c] > 0:
            upstream[c] = acc

    # Depth: longest chain of dependencies below each component (reverse topological order).
    depth = np.zeros(n_comp, dtype=np.int64)
    for c in reversed(order):
        if succ[c]:
            depth[c] = 1 + max(depth[d_] for d_ in succ[c])

    g = nx.DiGraph()
    g.add_nodes_from(range(n))
    g.add_edges_from(zip(src.tolist(), dst.tolist(), strict=True))
    pr = nx.pagerank(g, alpha=0.85, max_iter=200, tol=1e-8)

    return pd.DataFrame(
        {
            "package": nodes,
            "direct_dependents": in_deg.astype(np.int64),
            "transitive_dependents": np.rint(trans[comp]).astype(np.int64),
            "transitive_exact": exact[comp],
            "pagerank": np.array([pr[i] for i in range(n)]) * n,  # 1.0 = average node
            "n_dependencies": out_deg.astype(np.int64),
            "depth": depth[comp],
        }
    )
