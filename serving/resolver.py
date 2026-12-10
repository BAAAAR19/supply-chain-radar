"""Resolve the full transitive tree of each direct dependency with the deps.dev API.

For each direct requirement: use its pinned version, or the default version deps.dev reports
for unpinned ones, then call `:dependencies` for the resolved graph. deps.dev resolves graphs
some time after a release appears; until then the tree is built from `:requirements` (declared
direct requirements, extras skipped), taking each dependency's default version. Trees are merged
and deduplicated; each package keeps its shortest path from a direct dependency.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

from common.names import normalize
from serving.requirements import ParsedRequirement

API = "https://api.deps.dev/v3/systems/pypi/packages"
MAX_NODES = 3000
MAX_FALLBACK_NODES = 400  # per direct dependency, when building from declared requirements


class TTLCache:
    def __init__(self, ttl_s: float = 6 * 3600, max_items: int = 20000) -> None:
        self.ttl, self.max = ttl_s, max_items
        self._d: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Any | None:
        hit = self._d.get(key)
        if hit and time.monotonic() - hit[0] < self.ttl:
            return hit[1]
        return None

    def put(self, key: str, value: Any) -> None:
        if len(self._d) >= self.max:
            for k in list(self._d)[: self.max // 10]:
                self._d.pop(k, None)
        self._d[key] = (time.monotonic(), value)


@dataclass
class TreeNode:
    package: str
    version: str | None
    direct: bool
    path: list[str]


@dataclass
class Resolution:
    nodes: dict[str, TreeNode] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


class Resolver:
    def __init__(self, client: httpx.AsyncClient | None = None, concurrency: int = 16) -> None:
        self.client = client or httpx.AsyncClient(
            timeout=10.0, headers={"User-Agent": "supply-chain-radar/0.1"}
        )
        self.sem = asyncio.Semaphore(concurrency)
        self.cache = TTLCache()

    async def _get(self, url: str) -> dict[str, Any] | None:
        cached = self.cache.get(url)
        if cached is not None:
            return cached or None
        async with self.sem:
            try:
                r = await self.client.get(url)
            except httpx.HTTPError:
                return None
        if r.status_code == 404:
            self.cache.put(url, {})
            return None
        if r.status_code != 200:
            return None
        data = r.json()
        self.cache.put(url, data)
        return data

    async def default_version(self, name: str) -> str | None:
        data = await self._get(f"{API}/{quote(name, safe='')}")
        if not data:
            return None
        versions = data.get("versions", [])
        for v in versions:
            if v.get("isDefault"):
                return str(v["versionKey"]["version"])
        return str(versions[-1]["versionKey"]["version"]) if versions else None

    async def dependencies(self, name: str, version: str) -> dict[str, Any] | None:
        url = f"{API}/{quote(name, safe='')}/versions/{quote(version, safe='')}:dependencies"
        return await self._get(url)

    async def requirements(self, name: str, version: str) -> list[str] | None:
        """Declared direct requirements of one release, extras-only ones skipped."""
        url = f"{API}/{quote(name, safe='')}/versions/{quote(version, safe='')}:requirements"
        data = await self._get(url)
        if data is None:
            return None
        deps = (data.get("pypi") or {}).get("dependencies") or []
        out = []
        for d in deps:
            marker = d.get("environmentMarker") or ""
            if "extra" in marker:
                continue
            out.append(normalize(d["projectName"]))
        return sorted(set(out))

    async def requirements_graph(self, name: str, version: str) -> dict[str, Any] | None:
        """A `:dependencies`-shaped graph built breadth-first from declared requirements."""
        root = await self.requirements(name, version)
        if root is None:
            return None
        nodes = [{"versionKey": {"name": name, "version": version}, "relation": "SELF"}]
        edges: list[dict[str, int]] = []
        index = {normalize(name): 0}
        frontier = [(0, root)]
        while frontier and len(nodes) < MAX_FALLBACK_NODES:
            new = [d for _, deps in frontier for d in deps if d not in index]
            new = list(dict.fromkeys(new))[: MAX_FALLBACK_NODES - len(nodes)]
            versions = await asyncio.gather(*(self.default_version(d) for d in new))
            for d, v in zip(new, versions, strict=True):
                index[d] = len(nodes)
                nodes.append({"versionKey": {"name": d, "version": v}, "relation": "INDIRECT"})
            for parent, deps in frontier:
                edges += [{"fromNode": parent, "toNode": index[d]} for d in deps if d in index]
            reqs = await asyncio.gather(
                *(
                    self.requirements(d, v) if v else _none()
                    for d, v in zip(new, versions, strict=True)
                )
            )
            frontier = [(index[d], r) for d, r in zip(new, reqs, strict=True) if r]
        return {"nodes": nodes, "edges": edges}

    async def _graph(self, name: str, version: str) -> tuple[dict[str, Any] | None, bool]:
        graph = await self.dependencies(name, version)
        if graph is not None:
            return graph, False
        return await self.requirements_graph(name, version), True

    async def _one(
        self, req: ParsedRequirement
    ) -> tuple[ParsedRequirement, str | None, dict[str, Any] | None, str | None, bool]:
        version = req.pinned_version
        warning = None
        graph, declared = (await self._graph(req.name, version)) if version else (None, False)
        if graph is None:
            if version:
                warning = f"{req.name}=={version} not found on deps.dev; used the latest release"
            version = await self.default_version(req.name)
            graph, declared = (await self._graph(req.name, version)) if version else (None, False)
        if graph is None:
            warning = f"{req.name}: dependency tree unavailable from deps.dev"
        return req, version, graph, warning, declared

    async def resolve(self, reqs: list[ParsedRequirement]) -> Resolution:
        res = Resolution()
        results = await asyncio.gather(*(self._one(r) for r in reqs))
        declared = sorted(r.name for r, _, g, _, d in results if g and d)
        if declared:
            res.warnings.append(
                f"{len(declared)} trees built from declared requirements (deps.dev has not "
                f"resolved these releases yet): {', '.join(declared)}"
            )
        for req, version, graph, warning, _ in results:
            if warning:
                res.warnings.append(warning)
            res.nodes.setdefault(req.name, TreeNode(req.name, version, True, [req.name]))
            res.nodes[req.name].direct = True
            if not graph:
                continue
            for pkg, ver, path in _paths(graph, req.name):
                if len(res.nodes) >= MAX_NODES:
                    res.warnings.append(f"tree truncated at {MAX_NODES} packages")
                    return res
                cur = res.nodes.get(pkg)
                if cur is None or (not cur.direct and len(path) < len(cur.path)):
                    res.nodes[pkg] = TreeNode(pkg, ver, False, path)
        return res


def _paths(graph: dict[str, Any], root: str) -> list[tuple[str, str, list[str]]]:
    """Shortest path from the root node to every node in a deps.dev dependency graph."""
    nodes = graph.get("nodes", [])
    if not nodes:
        return []
    adj: dict[int, list[int]] = {}
    for e in graph.get("edges", []):
        adj.setdefault(e["fromNode"], []).append(e["toNode"])
    names = [normalize(n["versionKey"]["name"]) for n in nodes]
    versions = [n["versionKey"].get("version") for n in nodes]
    start = next((i for i, n in enumerate(nodes) if n.get("relation") == "SELF"), 0)
    prev: dict[int, int | None] = {start: None}
    q = deque([start])
    while q:
        u = q.popleft()
        for v in adj.get(u, []):
            if v not in prev:
                prev[v] = u
                q.append(v)
    out: list[tuple[str, str, list[str]]] = []
    for i in prev:
        if i == start:
            continue
        path: list[str] = []
        cur: int | None = i
        while cur is not None:
            path.append(names[cur])
            cur = prev[cur]
        path.reverse()
        path[0] = root
        out.append((names[i], versions[i], path))
    return out


async def _none() -> None:
    return None
