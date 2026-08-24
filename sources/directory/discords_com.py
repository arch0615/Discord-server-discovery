"""Discords.com, browsed through its public tag listings.

Checked before implementing (see docs/SOURCES.md):

* robots.txt permits `*`, disallowing only `/api/`, `/api-v2/`, `/auth`, `/rpc`
  and a couple of internal paths. The tag listings are not among them, and the
  internal API is — so this reads the pages a visitor sees and leaves the API
  alone even though it would be far more convenient.
* The listing pages return 200 to an honestly identified client with no
  challenge of any kind.

The listings are client-rendered, so the links are not in the initial HTML.
That is a rendering problem, not a permission problem — the site puts no gate in
front of them — and the project already has a renderer for exactly this shape of
page. The site's own search endpoint returns nothing without a session, so this
browses tags instead of pretending to search.
"""

from __future__ import annotations

import re

import httpx

from backend.core.config import Settings
from backend.core.logging import get_logger
from sources.crawler.browser import BrowserRenderer, check_availability
from sources.crawler.robots import RobotsCache
from sources.directory.base import DirectoryAdapter, DirectorySite
from sources.directory.protections import inspect
from sources.errors import ProviderUnavailable
from sources.rate_limit import RateLimiter

logger = get_logger(__name__)

SITE = DirectorySite(
    name="discords_com",
    base_url="https://discords.com",
    listing_url="https://discords.com/servers/tag/{tag}?page={page}",
    # A community's own page. Excludes /servers/tag/... and /servers/search,
    # which are listings rather than communities.
    detail_path=re.compile(r"^/servers/(?!tag/|search)[A-Za-z0-9_-]{3,}$"),
    requires_rendering=True,
    # The directory's own vocabulary, not ours. It categorises by interest, so
    # only a few of its tags contain work communities at all — naming them
    # beats reading every listing the site has.
    tags=(
        "Business",
        "Community",
        "Learning",
        "Support",
        "Technology",
        "Programming",
        "Money",
        "Career",
    ),
    max_pages=3,
)

#: Occupation keywords that suggest a directory tag. Deliberately small: a
#: directory's tags describe interests, and most occupations map to the same
#: few general ones rather than to something specific.
_TAG_HINTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"nurse|nursing|care|health|medical|cna", re.I), "Support"),
    (re.compile(r"driver|delivery|truck|courier|logistics", re.I), "Business"),
    (re.compile(r"warehouse|packag|forklift|material", re.I), "Business"),
    (re.compile(r"retail|cashier|sales|grocer", re.I), "Business"),
    (re.compile(r"cook|chef|kitchen|restaurant|server|barista", re.I), "Community"),
    (re.compile(r"clean|janitor|housekeep|maintenance", re.I), "Support"),
    (re.compile(r"security|guard", re.I), "Support"),
    (re.compile(r"teach|tutor|train|apprentice|student", re.I), "Learning"),
    (re.compile(r"tech|it |support|help ?desk|develop", re.I), "Technology"),
    (re.compile(r"pay|wage|salary|union|job|career|hiring", re.I), "Career"),
)


class DiscordsComDirectory(DirectoryAdapter):
    """Reads Discords.com tag listings."""

    site = SITE

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        rate_limiter: RateLimiter | None = None,
        client: httpx.AsyncClient | None = None,
        robots: RobotsCache | None = None,
        renderer: BrowserRenderer | None = None,
    ) -> None:
        super().__init__(
            settings=settings, rate_limiter=rate_limiter, client=client, robots=robots
        )
        self._renderer = renderer
        self._owns_renderer = renderer is None

    def tags_for(self, terms: list[str]) -> tuple[str, ...]:
        """Pick the directory's tags that suit an occupation's keywords.

        Always includes the general tags: a niche occupation is more likely to
        appear in a broad community than to have a tag of its own, and reading
        only a matched tag would miss most of what is there.
        """
        matched: list[str] = []
        joined = " ".join(terms)

        for pattern, tag in _TAG_HINTS:
            if pattern.search(joined) and tag not in matched:
                matched.append(tag)

        for fallback in ("Career", "Business", "Community"):
            if fallback not in matched:
                matched.append(fallback)

        return tuple(matched)

    async def close(self) -> None:
        if self._renderer is not None and self._owns_renderer:
            await self._renderer.close()
            self._renderer = None
        await super().close()

    async def _fetch(self, url: str) -> str:
        """Render the listing, because its links are written by script.

        The plain response is checked for a challenge first. Rendering a page
        that is gated would be working around the gate; rendering a page that
        is merely client-side is reading what the site serves.
        """
        try:
            response = await self._http().get(
                url,
                headers={"Accept": "text/html,application/xhtml+xml"},
                follow_redirects=True,
            )
        except httpx.HTTPError as error:
            raise ProviderUnavailable(
                f"Could not reach {self.name}.", provider=self.name
            ) from error

        verdict = inspect(response)
        if verdict.blocked:
            self._blocked = verdict.detail
            logger.warning(
                "Directory is protected; not attempting to work around it",
                extra={"source": self.name, "page_url": url},
            )
            from sources.directory.base import DirectoryBlocked

            raise DirectoryBlocked(f"{self.name}: {verdict.detail}", provider=self.name)

        if response.status_code != 200:
            raise ProviderUnavailable(
                f"{self.name} returned {response.status_code}.", provider=self.name
            )

        # This adapter's own settings, not the process-wide ones: an adapter
        # constructed with explicit settings must honour them.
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
