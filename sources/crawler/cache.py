"""Handing a fetched page from the crawl stage to the extraction stage.

Each pipeline stage queues the next rather than passing data to it, which keeps
a failing stage from costing anything but its own item. The cost is that the
extraction stage has only an id to work from, and used to re-fetch the page the
crawl stage had just downloaded — two requests to every site for one page.

A page body is too large to send through the broker, so the parsed result is
cached instead and the extraction stage reads it by URL. The cache is
best-effort by design: a miss falls back to fetching, which is exactly the old
behaviour, so nothing breaks when Redis is unavailable.
"""

from __future__ import annotations

import hashlib
import json

from backend.core.logging import get_logger
from backend.core.redis import cache_get, cache_set
from sources.crawler.parser import PageContent

logger = get_logger(__name__)

#: Long enough to cover a queue backlog between the two stages, short enough
#: that a page is re-fetched rather than re-read on a later job.
TTL_SECONDS = 900

#: Only the fields extraction reads. Titles and descriptions are already
#: persisted on the search result by the crawl stage.
_FIELDS = ("text", "links", "link_text")


def _name(url: str) -> str:
    """A key that is bounded regardless of how long the URL is."""
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return f"page:{digest}"


async def store(url: str, page: PageContent) -> bool:
    """Cache what extraction will need from this page."""
    payload = json.dumps(
        {
            "text": page.text,
            "links": page.links,
            "link_text": page.link_text,
        }
    )
    return await cache_set(_name(url), payload, ttl_seconds=TTL_SECONDS)


async def load(url: str) -> PageContent | None:
    """Read a cached page, or None if it is not there or is unreadable."""
    raw = await cache_get(_name(url))
    if raw is None:
        return None

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        logger.info("Cached page was not readable JSON", extra={"page_url": url})
        return None

    if not isinstance(payload, dict) or any(field not in payload for field in _FIELDS):
        return None

    return PageContent(
        url=url,
        text=str(payload["text"]),
        links=[str(link) for link in payload["links"]],
        link_text={str(k): str(v) for k, v in payload["link_text"].items()},
    )
