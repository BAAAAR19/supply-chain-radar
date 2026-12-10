"""Stream scorer (Cloud Run service behind a Pub/Sub push subscription).

For each new release: fetch its PyPI JSON metadata, download one artefact into memory (never
to disk, never installed or run), extract static features, score, write the row with the
Storage Write API, and post an alert when the score passes the threshold. Any exception
returns 500 so Pub/Sub retries; after the delivery limit the message goes to the dead-letter
topic and cannot block the stream.
"""

from __future__ import annotations

import base64
import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request

from stream.features import (
    MAX_ARCHIVE_BYTES,
    NameIndex,
    code_features,
    heuristic_code_score,
    metadata_features,
)

log = logging.getLogger("scorer")
THRESHOLD = float(os.environ.get("ALERT_THRESHOLD", "0.6"))
WEBHOOK = os.environ.get("ALERT_WEBHOOK_URL", "")
TOP_NAMES = Path(os.environ.get("TOP_NAMES", "artifacts/stream/top_packages.txt"))
MODEL_VERSION = "heuristic-v0"
UA = {"User-Agent": "supply-chain-radar/0.1 (stream scorer)"}

app = FastAPI(title="radar stream scorer")
_state: dict[str, Any] = {}


def _index() -> NameIndex:
    if "index" not in _state:
        names = TOP_NAMES.read_text().split() if TOP_NAMES.exists() else []
        _state["index"] = NameIndex(names)
    return _state["index"]


def _sink() -> Any:
    if "sink" not in _state:
        from common import config
        from stream.sink import StorageWriteSink

        _state["sink"] = StorageWriteSink(config.project_id())
    return _state["sink"]


def pick_artifact(urls: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Prefer the sdist (setup.py runs at install time), else the smallest wheel."""
    ok = [u for u in urls if u.get("size", 0) <= MAX_ARCHIVE_BYTES]
    sdists = [u for u in ok if u.get("packagetype") == "sdist"]
    if sdists:
        return sdists[0]
    wheels = sorted(
        (u for u in ok if u.get("packagetype") == "bdist_wheel"), key=lambda u: u.get("size", 0)
    )
    return wheels[0] if wheels else None


def metadata_score(name_f: dict[str, Any], meta_f: dict[str, Any]) -> tuple[float, list[str]]:
    rules = [
        (
            not name_f["name_is_popular"] and name_f["name_min_edit_distance"] <= 1,
            0.35,
            f"name is one edit from '{name_f['name_nearest_popular']}'",
        ),
        (
            bool(name_f["name_typo_patterns"]),
            0.15,
            "typosquat pattern: " + ", ".join(name_f["name_typo_patterns"]),
        ),
        (name_f["name_import_collision"], 0.25, "name matches a popular package's import name"),
        (meta_f["is_first_release"], 0.1, "first release of a new package"),
        (meta_f["email_disposable"], 0.2, "disposable e-mail domain"),
        (
            meta_f["empty_description"] and meta_f["missing_project_urls"],
            0.1,
            "no description and no project links",
        ),
        (meta_f["major_version_jump"] >= 10, 0.1, "large version jump"),
    ]
    score, reasons = 0.0, []
    for hit, w, why in rules:
        if hit:
            score += w
            reasons.append(why)
    return min(score, 1.0), reasons


async def score_release(msg: dict[str, Any], client: httpx.AsyncClient) -> dict[str, Any]:
    name, version = msg["name"], msg["version"]
    r = await client.get(f"https://pypi.org/pypi/{name}/{version}/json", headers=UA)
    if r.status_code == 404:  # already removed: often what happens to malware
        meta: dict[str, Any] = {"info": {}, "releases": {}, "urls": []}
    else:
        r.raise_for_status()
        meta = r.json()
    name_f = _index().features(name)
    meta_f = metadata_features(meta, version)
    m_score, m_reasons = metadata_score(name_f, meta_f)
    art = pick_artifact(meta.get("urls", []))
    code_f: dict[str, Any] = {}
    c_score, c_reasons = 0.0, list[str]()
    if art:
        a = await client.get(art["url"], headers=UA)
        a.raise_for_status()
        code_f = code_features(a.content, art["filename"])
        c_score, c_reasons = heuristic_code_score(code_f)
    score = 1 - (1 - m_score) * (1 - c_score)
    now = datetime.now(UTC)
    published = msg.get("published_at") or None
    latency = (now - datetime.fromisoformat(published)).total_seconds() if published else None
    return {
        "package": name,
        "version": version,
        "published_at": published,
        "seen_at": msg.get("seen_at"),
        "scored_at": now,
        "latency_seconds": latency,
        "metadata_score": m_score,
        "code_score": c_score,
        "score": score,
        "alerted": score >= THRESHOLD,
        "reasons": m_reasons + c_reasons,
        "artifact": art["filename"] if art else None,
        "features_json": json.dumps({**name_f, **meta_f, **code_f}, default=str),
        "model_version": MODEL_VERSION,
    }


async def alert(row: dict[str, Any], client: httpx.AsyncClient) -> None:
    if not WEBHOOK:
        return
    text = (
        f"Suspicious PyPI release {row['package']}=={row['version']} "
        f"(score {row['score']:.2f}): " + "; ".join(row["reasons"][:4])
    )
    # Slack reads "text", Discord reads "content".
    await client.post(WEBHOOK, json={"text": text, "content": text}, timeout=10)


@app.post("/pubsub")
async def pubsub_push(request: Request) -> dict[str, Any]:
    envelope = await request.json()
    try:
        data = json.loads(base64.b64decode(envelope["message"]["data"]))
    except (KeyError, ValueError) as exc:
        # A malformed message will never succeed: ack it (200) rather than retrying forever.
        log.error("bad message: %s", exc)
        return {"ok": False, "error": "bad message"}
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        try:
            row = await score_release(data, client)
        except httpx.HTTPError as exc:
            raise HTTPException(500, f"fetch failed: {exc}") from exc
        _sink().write([row])
        if row["alerted"]:
            await alert(row, client)
    return {"ok": True, "score": row["score"]}


@app.get("/healthz")
async def healthz() -> dict[str, Any]:
    return {"ok": True, "threshold": THRESHOLD}
