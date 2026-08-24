"""robots.txt fetching, caching, and evaluation.

Checking robots.txt is a hard requirement of this project, not a courtesy
(docs/CONVENTIONS.md, operating principle 5). It is enforced here so no crawl
path can bypass it by forgetting.

Two behaviours are deliberate and worth stating:

* **A missing or broken robots.txt means allowed.** That is what the standard
  says: absence of a rule is not a rule.
* **A robots.txt that cannot be fetched at all — a timeout, a 5xx — means
  disallowed.** The site is telling us nothing while under strain, and guessing
  "allowed" is exactly the wrong way to resolve that.
"""

from __future__ import annotations

import time
import urllib.robotparser
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlparse, urlunparse

import httpx

from backend.core.config import Settings, get_settings
from backend.core.logging import get_logger
from sources.http import build_client, default_headers, user_agent

logger = get_logger(__name__)

#: How long a fetched robots.txt is trusted. Long enough to avoid re-fetching
#: per page, short enough that a site changing its mind takes effect the same
#: day.
CACHE_TTL_SECONDS = 3600

#: A robots.txt larger than this is almost certainly not one.
MAX_ROBOTS_BYTES = 512_000


class RobotsDecision(StrEnum):
    """Why a URL was allowed or refused."""

    ALLOWED = "allowed"
    DISALLOWED = "disallowed"
    #: robots.txt could not be read, so we decline rather than assume.
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class RobotsVerdict:
    allowed: bool
    decision: RobotsDecision
    #: Crawl-delay the site asked for, when it named one.
    crawl_delay: float | None = None
    detail: str | None = None


@dataclass
class _CacheEntry:
    parser: urllib.robotparser.RobotFileParser | None
    decision: RobotsDecision
    fetched_at: float
    detail: str | None = None
    #: The file as fetched. Kept so a caller wanting a directive this parser
    #: does not understand — Content-Signal, for one — can read it without
    #: fetching robots.txt a second time.
    body: str = ""


class RobotsCache:
    """Per-origin robots.txt cache.

    Keyed by scheme+host+port, matching how robots.txt is scoped. One instance
    is shared by the crawler so a site's rules are fetched once, not per page.
    """

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: httpx.AsyncClient | None = None,
        ttl_seconds: int = CACHE_TTL_SECONDS,
    ) -> None:
        self.settings = settings or get_settings()
        self.ttl_seconds = ttl_seconds
        self._client = client
        self._owns_client = client is None
        self._cache: dict[str, _CacheEntry] = {}

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = build_client(
                timeout_seconds=min(10, self.settings.crawler_timeout_seconds),
                settings=self.settings,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None

    @staticmethod
    def origin_of(url: str) -> str:
        """The scheme+host+port a robots.txt applies to."""
        parsed = urlparse(url)
        return urlunparse((parsed.scheme, parsed.netloc, "", "", "", ""))

    async def _load(self, origin: str) -> _CacheEntry:
        """Fetch and parse one origin's robots.txt."""
        robots_url = f"{origin}/robots.txt"

        try:
            # Headers per request, not client defaults: an injected client
            # would otherwise fetch robots.txt anonymously.
            response = await self._http().get(
                robots_url, headers=default_headers(self.settings)
            )
        except httpx.HTTPError as error:
            logger.info(
                "Could not fetch robots.txt",
                extra={"origin": origin, "error_type": type(error).__name__},
            )
            return _CacheEntry(
                parser=None,
                decision=RobotsDecision.UNAVAILABLE,
                fetched_at=time.monotonic(),
                detail=f"robots.txt unreachable ({type(error).__name__})",
            )

        # 404 and other 4xx: no rules published, so nothing is disallowed.
        if 400 <= response.status_code < 500:
            return _CacheEntry(
                parser=None,
                decision=RobotsDecision.ALLOWED,
                fetched_at=time.monotonic(),
                detail=f"No robots.txt ({response.status_code})",
            )

        # 5xx: the site is unwell and told us nothing. Declining is the safe
        # reading — it is not permission.
        if response.status_code >= 500:
            return _CacheEntry(
                parser=None,
                decision=RobotsDecision.UNAVAILABLE,
                fetched_at=time.monotonic(),
                detail=f"robots.txt returned {response.status_code}",
            )

        body = response.text[:MAX_ROBOTS_BYTES]
        parser = urllib.robotparser.RobotFileParser()
        parser.set_url(robots_url)
        try:
            parser.parse(body.splitlines())
        except Exception as error:  # Broad: a malformed file must not crash a crawl.
            logger.info(
                "Could not parse robots.txt",
                extra={"origin": origin, "error_type": type(error).__name__},
            )
            return _CacheEntry(
                parser=None,
                decision=RobotsDecision.ALLOWED,
                fetched_at=time.monotonic(),
                detail="robots.txt could not be parsed; treating as permissive",
                body=body,
            )

        return _CacheEntry(
            parser=parser,
            decision=RobotsDecision.ALLOWED,
            fetched_at=time.monotonic(),
            body=body,
        )

    async def check(self, url: str) -> RobotsVerdict:
        """Decide whether ``url`` may be fetched."""
        if not self.settings.crawler_respect_robots_txt:
            # Configurable only so a self-hosted deployment can crawl its own
            # infrastructure. Leaving it on is the documented default.
            return RobotsVerdict(
                allowed=True,
                decision=RobotsDecision.ALLOWED,
                detail="robots.txt checking disabled by configuration",
            )

        entry = await self._entry(self.origin_of(url))

        if entry.decision is RobotsDecision.UNAVAILABLE:
            return RobotsVerdict(
                allowed=False, decision=RobotsDecision.UNAVAILABLE, detail=entry.detail
            )

        if entry.parser is None:
            return RobotsVerdict(
                allowed=True, decision=RobotsDecision.ALLOWED, detail=entry.detail
            )

        agent = user_agent(self.settings)
        allowed = entry.parser.can_fetch(agent, url)
        delay = entry.parser.crawl_delay(agent)

        return RobotsVerdict(
            allowed=allowed,
            decision=RobotsDecision.ALLOWED if allowed else RobotsDecision.DISALLOWED,
            crawl_delay=float(delay) if delay is not None else None,
            detail=None if allowed else "Disallowed by robots.txt",
        )

    async def _entry(self, origin: str) -> _CacheEntry:
        """One origin's cached rules, fetching them if they are missing or stale."""
        entry = self._cache.get(origin)
        if entry is None or (time.monotonic() - entry.fetched_at) > self.ttl_seconds:
            entry = await self._load(origin)
            self._cache[origin] = entry
        return entry

    async def body_for(self, url: str) -> str:
        """The raw robots.txt for a URL's origin, from the same cached fetch.

        Empty when it could not be read. Exists so a caller reading a directive
        urllib's parser does not understand does not have to fetch the file
        again — one robots.txt request per origin is the polite number.
        """
        entry = await self._entry(self.origin_of(url))
        return entry.body

    def clear(self) -> None:
        """Forget cached rules. Used by tests and by an operator forcing a recheck."""
        self._cache.clear()
