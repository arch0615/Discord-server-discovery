"""Fetching public web pages.

Every page the system reads comes through here. Concentrating it in one place
is what makes the crawl policy enforceable rather than aspirational: robots.txt,
per-domain rate limiting, size and content-type limits, and redirect handling
all apply because there is no other path to a page.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum
from urllib.parse import urlparse

import httpx

from backend.core.config import Settings, get_settings
from backend.core.logging import get_logger
from sources.crawler.robots import RobotsCache, RobotsDecision
from sources.http import build_client, default_headers
from sources.rate_limit import RateLimiter, RateLimitPolicy

logger = get_logger(__name__)

#: Pages larger than this are not worth reading for invite links, and reading
#: them anyway is how a crawler ends up downloading a video.
MAX_PAGE_BYTES = 4_000_000

#: Only these are parsed. Anything else is fetched-and-discarded at best.
HTML_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")

#: Hosts that are never fetched: private ranges and loopback, so a crawl cannot
#: be pointed at internal infrastructure by a malicious search result.
BLOCKED_HOSTS = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]"})  # noqa: S104

BLOCKED_HOST_SUFFIXES = (".local", ".internal", ".localhost")


class FetchOutcome(StrEnum):
    """Why a fetch succeeded or did not."""

    OK = "ok"
    ROBOTS_DISALLOWED = "robots_disallowed"
    ROBOTS_UNAVAILABLE = "robots_unavailable"
    BLOCKED_HOST = "blocked_host"
    NOT_HTML = "not_html"
    TOO_LARGE = "too_large"
    HTTP_ERROR = "http_error"
    TIMEOUT = "timeout"
    NETWORK_ERROR = "network_error"


@dataclass(frozen=True, slots=True)
class FetchResult:
    """The outcome of one page fetch."""

    url: str
    outcome: FetchOutcome
    #: Where the response actually came from, after redirects.
    final_url: str | None = None
    status_code: int | None = None
    content_type: str | None = None
    html: str | None = None
    duration_ms: float = 0.0
    error: str | None = None
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.outcome is FetchOutcome.OK and self.html is not None


def is_blocked_host(url: str) -> bool:
    """Whether a URL points somewhere a crawler must never go.

    Search results and page links are attacker-influenced input. Without this,
    a crafted result could aim the crawler at internal services — the request
    would come from inside the network, which is the whole trick.
    """
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return True
    if host in BLOCKED_HOSTS:
        return True
    if host.endswith(BLOCKED_HOST_SUFFIXES):
        return True

    # Private and link-local IPv4 ranges, checked without a DNS lookup.
    parts = host.split(".")
    if len(parts) == 4 and all(part.isdigit() for part in parts):
        octets = [int(part) for part in parts]
        if octets[0] == 10:
            return True
        if octets[0] == 127:
            return True
        if octets[0] == 172 and 16 <= octets[1] <= 31:
            return True
        if octets[0] == 192 and octets[1] == 168:
            return True
        if octets[0] == 169 and octets[1] == 254:
            return True
    return False


class PageFetcher:
    """Fetches public pages under the project's crawl policy."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        rate_limiter: RateLimiter | None = None,
        robots: RobotsCache | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.rate_limiter = rate_limiter or RateLimiter()
        self.robots = robots or RobotsCache(settings=self.settings, client=client)
        self._client = client
        self._owns_client = client is None

        self._default_policy = RateLimitPolicy(
            requests_per_minute=self.settings.crawler_requests_per_minute,
            max_concurrent=2,
            max_retries=2,
            base_backoff=timedelta(seconds=2),
        )

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = build_client(
                timeout_seconds=self.settings.crawler_timeout_seconds,
                settings=self.settings,
            )
        return self._client

    async def close(self) -> None:
        await self.robots.close()
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None

    def _target(self, url: str) -> str:
        """Rate-limit key.

        Keyed by host, not by URL: the limit protects a site, and a per-URL key
        would let a thousand pages on one domain go out at once.
        """
        host = (urlparse(url).hostname or "unknown").lower()
        self.rate_limiter.configure(host, self._default_policy)
        return host

    async def fetch(self, url: str) -> FetchResult:
        """Fetch one page.

        Never raises. Every failure mode is a FetchResult with an outcome, so a
        crawl worker can record what happened per URL rather than losing a
        batch to one bad page.
        """
        if is_blocked_host(url):
            logger.warning("Refused to fetch a blocked host", extra={"url": url})
            return FetchResult(
                url=url,
                outcome=FetchOutcome.BLOCKED_HOST,
                error="Host is private, loopback, or otherwise not public",
            )

        verdict = await self.robots.check(url)
        if not verdict.allowed:
            outcome = (
                FetchOutcome.ROBOTS_UNAVAILABLE
                if verdict.decision is RobotsDecision.UNAVAILABLE
                else FetchOutcome.ROBOTS_DISALLOWED
            )
            logger.info(
                "Skipping URL per robots.txt",
                extra={"url": url, "decision": verdict.decision.value},
            )
            return FetchResult(url=url, outcome=outcome, error=verdict.detail)

        target = self._target(url)

        # A site that publishes a crawl-delay is asking for a specific pace;
        # honour it over our default when it is slower.
        if verdict.crawl_delay:
            requested = max(1, int(60 / max(verdict.crawl_delay, 0.001)))
            if requested < self._default_policy.requests_per_minute:
                self.rate_limiter.configure(
                    target,
                    RateLimitPolicy(
                        requests_per_minute=requested,
                        max_concurrent=1,
                        max_retries=self._default_policy.max_retries,
                    ),
                )

        await self.rate_limiter.acquire(target)
        started = time.perf_counter()

        try:
            async with self.rate_limiter.slot(target):
                response = await self._http().get(
                    url,
                    headers={
                        **default_headers(self.settings),
                        "Accept": "text/html",
                    },
                    # Stated per request rather than relying on the client's
                    # default: a caller may supply its own client, and whether
                    # redirects are followed changes what this method returns.
                    follow_redirects=True,
                )
        except httpx.TimeoutException as error:
            self.rate_limiter.record_failure(target)
            return FetchResult(
                url=url,
                outcome=FetchOutcome.TIMEOUT,
                duration_ms=(time.perf_counter() - started) * 1000,
                error=type(error).__name__,
            )
        except httpx.HTTPError as error:
            self.rate_limiter.record_failure(target)
            return FetchResult(
                url=url,
                outcome=FetchOutcome.NETWORK_ERROR,
                duration_ms=(time.perf_counter() - started) * 1000,
                error=type(error).__name__,
            )

        duration_ms = (time.perf_counter() - started) * 1000
        content_type = response.headers.get("content-type", "").split(";")[0].strip()
        final_url = str(response.url)

        # A redirect can land somewhere the rules do not allow, so the
        # destination is re-checked rather than trusted because the origin was
        # fine.
        if final_url != url:
            if is_blocked_host(final_url):
                return FetchResult(
                    url=url,
                    final_url=final_url,
                    outcome=FetchOutcome.BLOCKED_HOST,
                    status_code=response.status_code,
                    duration_ms=duration_ms,
                    error="Redirected to a private or loopback host",
                )
            redirect_verdict = await self.robots.check(final_url)
            if not redirect_verdict.allowed:
                return FetchResult(
                    url=url,
                    final_url=final_url,
                    outcome=FetchOutcome.ROBOTS_DISALLOWED,
                    status_code=response.status_code,
                    duration_ms=duration_ms,
                    error="Redirect destination disallowed by robots.txt",
                )

        if response.status_code >= 400:
            self.rate_limiter.record_failure(target)
            return FetchResult(
                url=url,
                final_url=final_url,
                outcome=FetchOutcome.HTTP_ERROR,
                status_code=response.status_code,
                content_type=content_type or None,
                duration_ms=duration_ms,
                error=f"HTTP {response.status_code}",
            )

        if content_type and not content_type.startswith(HTML_CONTENT_TYPES):
            return FetchResult(
                url=url,
                final_url=final_url,
                outcome=FetchOutcome.NOT_HTML,
                status_code=response.status_code,
                content_type=content_type,
                duration_ms=duration_ms,
                error=f"Content type {content_type} is not a readable page",
            )

        if len(response.content) > MAX_PAGE_BYTES:
            return FetchResult(
                url=url,
                final_url=final_url,
                outcome=FetchOutcome.TOO_LARGE,
                status_code=response.status_code,
                content_type=content_type or None,
                duration_ms=duration_ms,
                error=f"Page is {len(response.content)} bytes",
            )

        self.rate_limiter.record_success(target)
        return FetchResult(
            url=url,
            final_url=final_url,
            outcome=FetchOutcome.OK,
            status_code=response.status_code,
            content_type=content_type or None,
            html=response.text,
            duration_ms=duration_ms,
            headers=dict(response.headers),
        )
