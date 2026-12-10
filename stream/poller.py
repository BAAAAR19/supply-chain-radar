"""Poll PyPI's recent-updates feed once a minute and publish unseen releases to Pub/Sub.

Dedupe state (name + version) lives in one small JSON object in GCS. A BigQuery lookup per
minute would cost the 10 MB minimum per query, ~430 GB a month; the GCS object costs a read
and a write per run. The feed is fetched politely: one request per run, with a User-Agent.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx
from defusedxml import ElementTree as ET  # the feed is untrusted input

from common.names import normalize

log = logging.getLogger("poller")
FEED = "https://pypi.org/rss/updates.xml"
TOPIC = os.environ.get("TOPIC", "new-releases")
STATE_URI = os.environ.get("STATE_URI", "")
MAX_SEEN = 20000


def parse_feed(xml_text: str) -> list[dict[str, str]]:
    root = ET.fromstring(xml_text)
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        if " " not in title:
            continue
        name, version = title.rsplit(" ", 1)
        pub = item.findtext("pubDate")
        published = parsedate_to_datetime(pub).astimezone(UTC).isoformat() if pub else ""
        out.append(
            {
                "name": normalize(name),
                "raw_name": name,
                "version": version,
                "published_at": published,
            }
        )
    return out


def _load_state() -> list[str]:
    if not STATE_URI.startswith("gs://"):
        return []
    import google.cloud.storage as storage

    bucket, _, blob = STATE_URI[5:].partition("/")
    b = storage.Client().bucket(bucket).blob(blob)
    return json.loads(b.download_as_text()) if b.exists() else []


def _save_state(seen: list[str]) -> None:
    if not STATE_URI.startswith("gs://"):
        return
    import google.cloud.storage as storage

    bucket, _, blob = STATE_URI[5:].partition("/")
    storage.Client().bucket(bucket).blob(blob).upload_from_string(
        json.dumps(seen[-MAX_SEEN:]), content_type="application/json"
    )


def new_releases(items: list[dict[str, str]], seen: list[str]) -> list[dict[str, str]]:
    known = set(seen)
    fresh = []
    for it in items:
        key = f"{it['name']}=={it['version']}"
        if key not in known:
            known.add(key)
            seen.append(key)
            fresh.append(it)
    return fresh


def main() -> None:
    from google.cloud import pubsub_v1  # type: ignore[attr-defined]

    from common import config

    logging.basicConfig(level=logging.INFO)
    r = httpx.get(FEED, timeout=20, headers={"User-Agent": "supply-chain-radar/0.1 (poller)"})
    r.raise_for_status()
    items = parse_feed(r.text)
    seen = _load_state()
    fresh = new_releases(items, seen)
    publisher = pubsub_v1.PublisherClient()
    topic = publisher.topic_path(config.project_id(), TOPIC)
    now = datetime.now(UTC).isoformat()
    futures = [
        publisher.publish(
            topic,
            json.dumps({**it, "seen_at": now}).encode(),
            name=it["name"],
            version=it["version"],
        )
        for it in fresh
    ]
    for f in futures:
        f.result(timeout=30)
    _save_state(seen)
    log.info("feed items %d, new %d", len(items), len(fresh))


if __name__ == "__main__":
    main()
