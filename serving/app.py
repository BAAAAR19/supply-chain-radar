"""Risk-report API and page (FastAPI on Cloud Run).

POST /api/report  {"requirements": "<requirements.txt contents>"}
GET  /            the page
GET  /model-card  the model card
"""

from __future__ import annotations

import html
import math
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from serving.requirements import parse_requirements
from serving.resolver import Resolver
from serving.store import ScoreStore

ROOT = Path(__file__).resolve().parent
MODEL_CARD = ROOT.parent / "ml" / "MODEL_CARD.md"
RATE_LIMIT = 20  # requests per IP per minute
MAX_BODY_CHARS = 200_000

state: dict[str, Any] = {}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    state["store"] = ScoreStore.load()
    state["resolver"] = Resolver()
    yield
    await state["resolver"].client.aclose()


app = FastAPI(title="Supply-chain risk radar", lifespan=lifespan)
_hits: dict[str, deque[float]] = defaultdict(deque)


def _rate_limited(ip: str) -> bool:
    now = time.monotonic()
    q = _hits[ip]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        return True
    q.append(now)
    return False


class ReportRequest(BaseModel):
    requirements: str = Field(..., max_length=MAX_BODY_CHARS)


def _clean(v: Any) -> Any:
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if hasattr(v, "tolist"):
        return v.tolist()
    return v


@app.post("/api/report")
async def report(body: ReportRequest, request: Request) -> dict[str, Any]:
    ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "?")
    if _rate_limited(ip.split(",")[0].strip()):
        raise HTTPException(429, "Too many requests; try again in a minute.")
    t0 = time.perf_counter()
    parsed = parse_requirements(body.requirements)
    if not parsed.requirements:
        return {
            "packages": [],
            "summary": "No PyPI packages found in the input.",
            "warnings": parsed.warnings,
            "rejected": parsed.rejected,
        }
    store: ScoreStore = state["store"]
    resolution = await state["resolver"].resolve(parsed.requirements)

    rows = []
    for node in resolution.nodes.values():
        s = store.get(node.package)
        row: dict[str, Any] = {
            "package": node.package,
            "version": node.version,
            "direct": node.direct,
            "path": node.path,
            "scored": s is not None,
        }
        if s:
            row.update(
                {
                    k: _clean(s.get(k))
                    for k in (
                        "score",
                        "probability",
                        "risk_pct",
                        "risk_tier",
                        "popularity_tier",
                        "reasons",
                        "transitive_dependents",
                        "degraded",
                    )
                }
            )
        rows.append(row)
    rows.sort(key=lambda r: (-(r.get("risk_pct") or -1), r["package"]))

    scored = [r for r in rows if r["scored"]]
    top1 = sum(1 for r in scored if r.get("risk_tier") == "top 1%")
    summary = (
        f"{top1} of your {len(rows)} packages are in the top 1% risk tier "
        f"({len(scored)} scored, {len(rows) - len(scored)} outside the scored universe). "
        "For scale: in the 2023-24 validation year about 1 in 10 top-1% packages got an "
        "advisory, against 1 in 550 overall. Widely used packages rank high because they are "
        "scrutinised more."
    )
    return {
        "summary": summary,
        "packages": rows,
        "direct": len(parsed.requirements),
        "total": len(rows),
        "scored_at": store.scored_at,
        "degraded": any(r.get("degraded") for r in scored),
        "warnings": parsed.warnings + resolution.warnings,
        "rejected": parsed.rejected,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000),
    }


@app.get("/", response_class=FileResponse)
async def index() -> FileResponse:
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/model-card", response_class=HTMLResponse)
async def model_card() -> HTMLResponse:
    text = MODEL_CARD.read_text() if MODEL_CARD.exists() else "Model card not generated yet."
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><title>Model card</title>"
        "<style>body{font:15px/1.6 system-ui;max-width:860px;margin:40px auto;padding:0 16px}"
        "pre{white-space:pre-wrap}</style><pre>" + html.escape(text) + "</pre>"
    )


@app.get("/healthz")
async def healthz() -> dict[str, Any]:
    store: ScoreStore = state["store"]
    return {"ok": True, "scored_packages": store.universe_size, "scored_at": store.scored_at}
