"""Browser rendering for pages that need JavaScript.

Used sparingly and deliberately. A rendered page costs roughly an order of
magnitude more time and memory than an HTTP fetch, so the crawler reaches for
this only when a static fetch produced a page with no usable content — a
directory that renders its listings client-side, for instance.

The import is deferred and optional: a deployment that never enables rendering
should not have to install a browser binary. When Playwright is absent, this
reports itself unavailable rather than failing at import time.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from backend.core.config import Settings, get_settings
from backend.core.logging import get_logger
from sources.crawler.fetcher import FetchOutcome, FetchResult, is_blocked_host
from sources.crawler.robots import RobotsCache, RobotsDecision
from sources.http import user_agent

if TYPE_CHECKING:
    from playwright.async_api import Browser, Playwright

logger = get_logger(__name__)

#: How long to wait after the document loads for client-side rendering to
#: produce content. Bounded: a page that never settles still has whatever it
#: managed to render.
SETTLE_TIMEOUT_MS = 5_000

#: Resource types never worth downloading to read a page's text and links.
#: Blocking them is most of why rendering is affordable at all.
BLOCKED_RESOURCE_TYPES = frozenset(
    {"image", "media", "font", "stylesheet", "websocket", "manifest", "other"}
)


@dataclass(frozen=True, slots=True)
class BrowserAvailability:
    """Whether rendering can be used, and why not when it cannot."""

    available: bool
    detail: str


def check_availability(settings: Settings | None = None) -> BrowserAvailability:
    """Report whether browser rendering is usable, without starting one."""
    settings = settings or get_settings()

    if not settings.crawler_browser_enabled:
        return BrowserAvailability(False, "Browser rendering disabled by configuration")

    try:
        import playwright.async_api  # noqa: F401
    except ImportError:
        return BrowserAvailability(
            False,
            "Playwright is not installed. Run: uv sync --extra browser "
            "&& uv run playwright install chromium",
        )

    return BrowserAvailability(True, "Browser rendering available")


class BrowserRenderer:
    """Renders pages in a headless browser.

    One browser process is shared across renders; each page gets its own
    context so cookies and storage never leak between the sites being read.
    """

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        robots: RobotsCache | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.robots = robots or RobotsCache(settings=self.settings)
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._lock = asyncio.Lock()
        self._semaphore = asyncio.Semaphore(max(1, self.settings.crawler_browser_concurrency))

    @property
    def availability(self) -> BrowserAvailability:
        return check_availability(self.settings)

    async def _ensure_browser(self) -> Browser:
        """Start the browser on first use, once, even under concurrency."""
        async with self._lock:
            if self._browser is not None:
                return self._browser

            from playwright.async_api import async_playwright

            self._playwright = await async_playwright().start()
            self._browser = await self._playwright.chromium.launch(
                headless=True,
                args=[
                    "--disable-dev-shm-usage",
                    "--disable-gpu",
                    "--no-sandbox",
                ],
            )
            logger.info("Started headless browser")
            return self._browser

    async def close(self) -> None:
        """Shut the browser down. Safe to call more than once.

        A leaked browser process outlives the worker and holds hundreds of
        megabytes, so this runs in a finally block wherever a renderer is used.
        """
        async with self._lock:
            if self._browser is not None:
                await self._browser.close()
                self._browser = None
            if self._playwright is not None:
                await self._playwright.stop()
                self._playwright = None
        await self.robots.close()

    async def render(self, url: str) -> FetchResult:
        """Render one page and return its HTML.

        Applies the same policy as the HTTP fetcher — blocked hosts, robots.txt,
        redirect re-checking — because a different code path must not become a
        way around the crawl rules.
        """
        availability = self.availability
        if not availability.available:
            return FetchResult(
                url=url, outcome=FetchOutcome.NETWORK_ERROR, error=availability.detail
            )

        if is_blocked_host(url):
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
            return FetchResult(url=url, outcome=outcome, error=verdict.detail)

        started = time.perf_counter()

        try:
            browser = await self._ensure_browser()
        except Exception as error:
            logger.warning(
                "Could not start the browser",
                extra={"error_type": type(error).__name__},
            )
            return FetchResult(
                url=url,
                outcome=FetchOutcome.NETWORK_ERROR,
                error=f"Browser unavailable ({type(error).__name__})",
            )

        async with self._semaphore:
            context = None
            try:
                context = await browser.new_context(
                    user_agent=user_agent(self.settings),
                    java_script_enabled=True,
                    ignore_https_errors=False,
                )
                page = await context.new_page()
                await page.route("**/*", _block_heavy_resources)

                timeout_ms = self.settings.crawler_browser_timeout_seconds * 1000

                response = await page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=timeout_ms,
                )

                # domcontentloaded alone is too early: it fires before
                # client-side rendering has produced anything, which is the
                # exact case this renderer exists for. Wait for the network to
                # settle afterwards — but bounded and swallowed, because many
                # pages hold a connection open forever and waiting for real
                # silence would mean paying the full timeout on every one.
                # A page that never goes idle still has whatever it rendered
                # so far, which is usually enough, so the timeout is suppressed.
                with contextlib.suppress(Exception):
                    await page.wait_for_load_state(
                        "networkidle", timeout=min(SETTLE_TIMEOUT_MS, timeout_ms)
                    )

                final_url = page.url
                if final_url != url and is_blocked_host(final_url):
                    return FetchResult(
                        url=url,
                        final_url=final_url,
                        outcome=FetchOutcome.BLOCKED_HOST,
                        error="Redirected to a private or loopback host",
                    )

                html = await page.content()
                duration_ms = (time.perf_counter() - started) * 1000

                return FetchResult(
                    url=url,
                    final_url=final_url,
                    outcome=FetchOutcome.OK,
                    status_code=response.status if response else None,
                    content_type="text/html",
                    html=html,
                    duration_ms=duration_ms,
                )

            except Exception as error:
                duration_ms = (time.perf_counter() - started) * 1000
                name = type(error).__name__
                outcome = (
                    FetchOutcome.TIMEOUT if "Timeout" in name else FetchOutcome.NETWORK_ERROR
                )
                logger.info(
                    "Browser render failed",
                    extra={"url": url, "error_type": name},
                )
                return FetchResult(
                    url=url,
                    outcome=outcome,
                    duration_ms=duration_ms,
                    error=name,
                )
            finally:
                # Always closed, even on failure: a leaked context is a leaked
                # tab, and enough of them exhaust the worker's memory.
                if context is not None:
                    await context.close()


async def _block_heavy_resources(route: Any) -> None:
    """Refuse downloads that cannot contain text or links."""
    if route.request.resource_type in BLOCKED_RESOURCE_TYPES:
        await route.abort()
    else:
        await route.continue_()


def should_render(result: FetchResult, *, min_text_chars: int = 200) -> bool:
    """Whether a statically fetched page is worth re-fetching in a browser.

    The signal is a page that loaded successfully but carries almost no text —
    the shape of a client-rendered application. Rendering everything would cost
    an order of magnitude more for no benefit on the pages that already worked.
    """
    if not result.ok or result.html is None:
        return False

    from sources.crawler.parser import parse_page

    page = parse_page(result.html, result.final_url or result.url)
    return len(page.text) < min_text_chars and not page.links
