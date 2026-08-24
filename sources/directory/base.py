"""Reading public Discord directories.

A directory is browsed, not queried: it publishes listing pages grouped by tag,
and the useful output is the set of community pages those listings link to.
That is why this implements SourceAdapter rather than SearchProvider — pretending
a tag listing is a search would mean inventing a query the site never answered.

Each adapter yields links to community *detail* pages and stops there. The
existing crawl and extract stages already know how to read a page and pull an
invite out of it, and a listing's card markup is the most volatile part of any
of these sites — their class names are build hashes. A URL pattern is stable;
a card layout is not.

Every fetch is checked against robots.txt first, and any response that turns out
to be an anti-abuse challenge disables the adapter for that run rather than
being worked around (docs/CONVENTIONS.md section 9).
"""

from __future__ import annotations

import abc
import re
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import urljoin, urlparse

import httpx

from backend.core.config import Settings, get_settings
from backend.core.enums import SourceStatus, SourceType
from backend.core.logging import get_logger
from sources.base import ProviderHealth, SearchResultItem, SourceAdapter
from sources.crawler.browser import BrowserRenderer, check_availability
from sources.crawler.robots import RobotsCache
from sources.directory.protections import (
    ContentSignals,
    inspect,
    parse_content_signals,
)
from sources.errors import ProviderError, ProviderUnavailable
from sources.http import build_client, default_headers
from sources.rate_limit import RateLimiter, RateLimitPolicy

logger = get_logger(__name__)


class DirectoryBlocked(ProviderError):
    """The directory served a challenge or refused us.

    Deliberately not retryable: retrying a challenge is how a polite crawler
    becomes an impolite one, and no amount of repetition turns a refusal into
    permission.

    It descends from ProviderError rather than ProviderUnavailable, and that
    is load-bearing rather than tidy. Celery's autoretry_for matches by
    isinstance, so while this was a kind of "unavailable" — a class marked
    retryable — a challenge was retried automatically, whatever the
    ``retryable`` attribute below said. Being blocked is not an outage.
    """

    retryable = False


@dataclass(frozen=True, slots=True)
class DirectorySite:
    """Everything that differs between one directory and the next."""

    #: Stable identifier, used in configuration, logs, and attribution.
    name: str
    base_url: str
    #: Format string with a `{tag}` slot, and `{page}` when the site pages.
    listing_url: str
    #: Matches the path of a community's own page on this site.
    detail_path: re.Pattern[str]
    #: Listing pages are client-rendered and need a browser to read.
    requires_rendering: bool = False
    #: Tags this directory publishes that are worth reading for work
    #: communities. Directories categorise by hobby, so the overlap is small
    #: and naming it explicitly beats crawling everything.
    tags: tuple[str, ...] = field(default_factory=tuple)
    #: Pages to read per tag before moving on.
    max_pages: int = 3


class DirectoryAdapter(SourceAdapter):
    """Browses one directory's public listing pages."""

    source_type = SourceType.DIRECTORY

    #: Set by each concrete adapter.
    site: DirectorySite

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        rate_limiter: RateLimiter | None = None,
        client: httpx.AsyncClient | None = None,
        robots: RobotsCache | None = None,
        renderer: BrowserRenderer | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.default_policy = RateLimitPolicy(
            requests_per_minute=self.settings.directory_requests_per_minute,
            max_concurrent=1,
            max_retries=2,
            base_backoff=timedelta(seconds=3),
            max_backoff=timedelta(seconds=60),
        )
        super().__init__(rate_limiter)

        self._client = client
        self._owns_client = client is None
        self._robots = robots or RobotsCache(settings=self.settings)
        self._signals: ContentSignals | None = None
        self._renderer = renderer
        self._owns_renderer = renderer is None
        #: Set once a challenge is seen, so the rest of the run stops asking.
        self._blocked: str | None = None

    @property
    def name(self) -> str:  # type: ignore[override]
        return self.site.name

    @property
    def is_configured(self) -> bool:
        """Directories need no credentials, only permission to be read."""
        return self.settings.crawler_respect_robots_txt is not None

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = build_client(
                timeout_seconds=self.settings.crawler_timeout_seconds,
                settings=self.settings,
            )
        return self._client

    async def close(self) -> None:
        if self._renderer is not None and self._owns_renderer:
            await self._renderer.close()
            self._renderer = None
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None
        await self._robots.close()
        return None

    # ------------------------------------------------------------------
    # Permission
    # ------------------------------------------------------------------

    async def content_signals(self) -> ContentSignals:
        """What this site says its content may be used for.

        Read from robots.txt once per adapter. An unreadable file yields no
        signals, which the specification defines as neither granting nor
        restricting — so nothing is inferred from its absence.
        """
        if self._signals is not None:
            return self._signals

        # From the robots cache's own fetch, not a second request: one
        # robots.txt fetch per origin is the polite number, and this file is
        # the same one the crawl rules came from.
        self._signals = parse_content_signals(await self._robots.body_for(self.site.base_url))
        return self._signals

    async def _may_fetch(self, url: str) -> bool:
        verdict = await self._robots.check(url)
        if not verdict.allowed:
            logger.info(
                "Directory URL refused by robots.txt",
                extra={
                    "source": self.name,
                    "page_url": url,
                    "decision": verdict.decision.value,
                },
            )
        return verdict.allowed

    # ------------------------------------------------------------------
    # Health
    # ------------------------------------------------------------------

    async def health_check(self) -> ProviderHealth:
        """Report state without reading a listing page."""
        if self._blocked:
            return ProviderHealth(
                name=self.name, status=SourceStatus.DISABLED, detail=self._blocked
            )

        signals = await self.content_signals()
        if not signals.permits_indexing:
            return ProviderHealth(
                name=self.name,
                status=SourceStatus.DISABLED,
                detail="The site's robots.txt sets Content-Signal: search=no.",
            )

        blocked_for = self.rate_limiter.blocked_for(self.target)
        if blocked_for > 0:
            return ProviderHealth(
                name=self.name,
                status=SourceStatus.RATE_LIMITED,
                detail=f"Rate limited for another {blocked_for:.0f}s",
            )

        failures = self.rate_limiter.failure_count(self.target)
        if failures >= 3:
            return ProviderHealth(
                name=self.name,
                status=SourceStatus.DEGRADED,
                detail=f"{failures} consecutive failures",
            )

        return ProviderHealth(
            name=self.name,
            status=SourceStatus.HEALTHY,
            detail=f"{len(self.site.tags)} tags configured",
        )

    # ------------------------------------------------------------------
    # Browsing
    # ------------------------------------------------------------------

    async def browse(
        self, *, tags: tuple[str, ...] | None = None, limit: int = 50
    ) -> list[SearchResultItem]:
        """Collect community page links from this directory's listings.

        Tags are read in order and pages within a tag in order, stopping as
        soon as ``limit`` links have been gathered — a directory is effectively
        unbounded, so the budget is what makes a run finish.
        """
        signals = await self.content_signals()
        if not signals.permits_indexing:
            raise DirectoryBlocked(
                f"{self.name} sets Content-Signal: search=no.", provider=self.name
            )

        found: dict[str, SearchResultItem] = {}

        for tag in tags or self.site.tags:
            for page in range(1, self.site.max_pages + 1):
                if len(found) >= limit:
                    return list(found.values())[:limit]

                url = self.site.listing_url.format(tag=tag, page=page)
                links = await self._listing_links(url)
                if not links:
                    # An empty page means the tag is exhausted; the next page
                    # would be empty too.
                    break

                for rank, link in enumerate(links, start=len(found) + 1):
                    if link in found:
                        continue
                    found[link] = SearchResultItem(
                        title=None,
                        url=link,
                        # The listing card carries no reliable text; the detail
                        # page the crawl stage fetches has the real
                        # description, and it fills these in.
                        snippet=None,
                        rank=rank,
                        source_type=self.source_type,
                        raw={"directory": self.name, "tag": tag, "listing_url": url},
                    )
                    if len(found) >= limit:
                        break

        return list(found.values())[:limit]

    async def _listing_links(self, url: str) -> list[str]:
        """Fetch one listing page and return the community links on it."""
        if self._blocked:
            raise DirectoryBlocked(self._blocked, provider=self.name)

        if not await self._may_fetch(url):
            return []

        async def fetch() -> str:
            return await self._fetch(url)

        html = await self._guarded("listing", fetch)
        return self.extract_links(html, url)

    async def _fetch(self, url: str) -> str:
        """One listing request, with challenge detection.

        The plain response is always fetched first, even for a site whose
        listings need rendering. That order is the point: a challenge is
        detected before a browser is ever pointed at the page, so rendering can
        never become a way around one. Rendering a page that is merely
        client-side is reading what the site serves; rendering past a gate is
        not, and this cannot do the second.
        """
        try:
            response = await self._http().get(
                url,
                headers={
                    **default_headers(self.settings),
                    "Accept": "text/html,application/xhtml+xml",
                },
                follow_redirects=True,
            )
        except httpx.HTTPError as error:
            raise ProviderUnavailable(
                f"Could not reach {self.name}.", provider=self.name
            ) from error

        verdict = inspect(response)
        if verdict.blocked:
            # Recorded on the adapter so the rest of the run stops asking.
            # Trying again — with a different User-Agent, through a browser, or
            # at all — is precisely what this project does not do.
            self._blocked = verdict.detail
            logger.warning(
                "Directory is protected; not attempting to work around it",
                extra={
                    "source": self.name,
                    "page_url": url,
                    "protection": verdict.protection.value,
                },
            )
            raise DirectoryBlocked(f"{self.name}: {verdict.detail}", provider=self.name)

        if response.status_code >= 500:
            raise ProviderUnavailable(
                f"{self.name} returned {response.status_code}.", provider=self.name
            )
        if response.status_code != 200:
            raise ProviderUnavailable(
                f"{self.name} returned an unexpected {response.status_code}.",
                provider=self.name,
            )

        if not self.site.requires_rendering:
            return response.text

        return await self._render(url)

    async def _render(self, url: str) -> str:
        """Read a listing whose links are written by script."""
        availability = check_availability(self.settings)
        if not availability.available:
            # The static HTML carries the site's chrome but none of its
            # listings, so returning it would look like an empty directory
            # rather than a missing dependency.
            raise ProviderUnavailable(
                f"{self.name} renders its listings in the browser, and no "
                f"renderer is available: {availability.detail}",
                provider=self.name,
            )

        if self._renderer is None:
            self._renderer = BrowserRenderer(settings=self.settings, robots=self._robots)

        rendered = await self._renderer.render(url)
        if not rendered.ok or rendered.html is None:
            raise ProviderUnavailable(
                f"Could not render a {self.name} listing: {rendered.error}",
                provider=self.name,
            )

        return rendered.html

    def extract_links(self, html: str, page_url: str) -> list[str]:
        """Absolute community-page URLs found on one listing page.

        Matching on the URL shape rather than on the card markup: these sites
        build their class names from content hashes, so a selector is stale
        after the next deploy while a path pattern survives it.
        """
        links: list[str] = []
        seen: set[str] = set()

        for href in re.findall(r'href="([^"]+)"', html):
            absolute = urljoin(page_url, href)
            path = urlparse(absolute).path
            if not self.site.detail_path.match(path):
                continue
            if absolute in seen:
                continue
            seen.add(absolute)
            links.append(absolute)

        return links

    @abc.abstractmethod
    def tags_for(self, terms: list[str]) -> tuple[str, ...]:
        """Which of this directory's tags suit an occupation's keywords."""
