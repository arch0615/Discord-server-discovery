"""Page fetching and robots.txt enforcement.

The rules here are the difference between a research tool and something a site
operator has to block, so they are tested rather than assumed.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from backend.core.config import Settings
from sources.crawler.fetcher import FetchOutcome, PageFetcher, is_blocked_host
from sources.crawler.robots import RobotsCache, RobotsDecision

ROBOTS_ALLOW_ALL = "User-agent: *\nAllow: /\n"
ROBOTS_DENY_ALL = "User-agent: *\nDisallow: /\n"
ROBOTS_DENY_PRIVATE = "User-agent: *\nDisallow: /private/\n"

PAGE_HTML = "<html><head><title>Test</title></head><body>Hello</body></html>"


def _settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "crawler_requests_per_minute": 6000,
        "crawler_timeout_seconds": 5,
        "crawler_respect_robots_txt": True,
    }
    return Settings(**(base | overrides))


def _fetcher(handler: Any, *, settings: Settings | None = None) -> PageFetcher:
    resolved = settings or _settings()
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return PageFetcher(
        settings=resolved,
        robots=RobotsCache(settings=resolved, client=client),
        client=client,
    )


def _site(robots: str, pages: dict[str, httpx.Response] | None = None) -> Any:
    """Handler serving one robots.txt and a set of pages."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        if pages and request.url.path in pages:
            return pages[request.url.path]
        return httpx.Response(
            200, text=PAGE_HTML, headers={"content-type": "text/html; charset=utf-8"}
        )

    return handler


# ---------------------------------------------------------------------------
# robots.txt
# ---------------------------------------------------------------------------


async def test_an_allowed_page_is_fetched() -> None:
    fetcher = _fetcher(_site(ROBOTS_ALLOW_ALL))

    result = await fetcher.fetch("https://example.test/page")

    assert result.ok
    assert result.outcome is FetchOutcome.OK
    assert result.html == PAGE_HTML


async def test_a_disallowed_page_is_not_fetched() -> None:
    fetched: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS_DENY_ALL)
        fetched.append(request.url.path)
        return httpx.Response(200, text=PAGE_HTML)

    fetcher = _fetcher(handler)
    result = await fetcher.fetch("https://example.test/page")

    assert result.outcome is FetchOutcome.ROBOTS_DISALLOWED
    assert fetched == []


async def test_only_the_disallowed_path_is_refused() -> None:
    fetcher = _fetcher(_site(ROBOTS_DENY_PRIVATE))

    blocked = await fetcher.fetch("https://example.test/private/page")
    allowed = await fetcher.fetch("https://example.test/public/page")

    assert blocked.outcome is FetchOutcome.ROBOTS_DISALLOWED
    assert allowed.ok


async def test_a_missing_robots_txt_means_allowed() -> None:
    """Absence of a rule is not a rule."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(
            200, text=PAGE_HTML, headers={"content-type": "text/html"}
        )

    fetcher = _fetcher(handler)
    result = await fetcher.fetch("https://example.test/page")

    assert result.ok


async def test_an_unreadable_robots_txt_means_declined() -> None:
    """A site under strain told us nothing; that is not permission."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(503)
        return httpx.Response(200, text=PAGE_HTML)

    fetcher = _fetcher(handler)
    result = await fetcher.fetch("https://example.test/page")

    assert result.outcome is FetchOutcome.ROBOTS_UNAVAILABLE


async def test_an_unreachable_robots_txt_means_declined() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, text=PAGE_HTML)

    fetcher = _fetcher(handler)
    result = await fetcher.fetch("https://example.test/page")

    assert result.outcome is FetchOutcome.ROBOTS_UNAVAILABLE


async def test_robots_is_fetched_once_per_origin() -> None:
    """Re-fetching per page would multiply our footprint on every site."""
    robots_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal robots_calls
        if request.url.path == "/robots.txt":
            robots_calls += 1
            return httpx.Response(200, text=ROBOTS_ALLOW_ALL)
        return httpx.Response(
            200, text=PAGE_HTML, headers={"content-type": "text/html"}
        )

    fetcher = _fetcher(handler)
    for index in range(5):
        await fetcher.fetch(f"https://example.test/page{index}")

    assert robots_calls == 1


async def test_each_origin_gets_its_own_rules() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            allowed = request.url.host == "open.test"
            return httpx.Response(
                200, text=ROBOTS_ALLOW_ALL if allowed else ROBOTS_DENY_ALL
            )
        return httpx.Response(
            200, text=PAGE_HTML, headers={"content-type": "text/html"}
        )

    fetcher = _fetcher(handler)

    assert (await fetcher.fetch("https://open.test/page")).ok
    assert (
        await fetcher.fetch("https://closed.test/page")
    ).outcome is FetchOutcome.ROBOTS_DISALLOWED


async def test_a_malformed_robots_txt_does_not_crash_the_crawl() -> None:
    fetcher = _fetcher(_site("\x00\x01 not a robots file ￿"))

    result = await fetcher.fetch("https://example.test/page")

    assert result.outcome in {FetchOutcome.OK, FetchOutcome.ROBOTS_DISALLOWED}


async def test_robots_checking_can_be_disabled_for_self_hosted_crawls() -> None:
    fetcher = _fetcher(
        _site(ROBOTS_DENY_ALL), settings=_settings(crawler_respect_robots_txt=False)
    )

    result = await fetcher.fetch("https://example.test/page")

    assert result.ok


async def test_a_crawl_delay_is_read_from_robots() -> None:
    cache_client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, text="User-agent: *\nAllow: /\nCrawl-delay: 10\n"
            )
        )
    )
    cache = RobotsCache(settings=_settings(), client=cache_client)

    verdict = await cache.check("https://example.test/page")

    assert verdict.allowed
    assert verdict.crawl_delay == 10.0
    assert verdict.decision is RobotsDecision.ALLOWED


# ---------------------------------------------------------------------------
# Blocked hosts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/admin",
        "http://127.0.0.1:8000/",
        "http://10.0.0.5/",
        "http://192.168.1.1/",
        "http://172.16.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://db.internal/",
        "http://service.local/",
        "not-a-url",
    ],
)
def test_private_and_loopback_hosts_are_blocked(url: str) -> None:
    """Search results are attacker-influenced; a crafted one must not aim the
    crawler at internal services."""
    assert is_blocked_host(url) is True


@pytest.mark.parametrize(
    "url",
    ["https://example.test/", "https://reddit.com/r/x", "http://8.8.8.8/"],
)
def test_public_hosts_are_allowed(url: str) -> None:
    assert is_blocked_host(url) is False


async def test_a_blocked_host_is_never_requested() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, text=PAGE_HTML)

    fetcher = _fetcher(handler)
    result = await fetcher.fetch("http://169.254.169.254/latest/meta-data/")

    assert result.outcome is FetchOutcome.BLOCKED_HOST
    assert calls == []


async def test_a_redirect_to_a_private_host_is_refused() -> None:
    """A public URL that redirects inward is the same attack, one hop later."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS_ALLOW_ALL)
        if request.url.host == "example.test":
            return httpx.Response(
                302, headers={"location": "http://169.254.169.254/meta"}
            )
        return httpx.Response(200, text=PAGE_HTML)

    fetcher = _fetcher(handler)
    result = await fetcher.fetch("https://example.test/redirect")

    assert result.outcome is FetchOutcome.BLOCKED_HOST


# ---------------------------------------------------------------------------
# Response handling
# ---------------------------------------------------------------------------


async def test_a_non_html_response_is_not_parsed() -> None:
    fetcher = _fetcher(
        _site(
            ROBOTS_ALLOW_ALL,
            {
                "/file.pdf": httpx.Response(
                    200, content=b"%PDF-1.4", headers={"content-type": "application/pdf"}
                )
            },
        )
    )

    result = await fetcher.fetch("https://example.test/file.pdf")

    assert result.outcome is FetchOutcome.NOT_HTML
    assert result.html is None


async def test_an_oversized_page_is_discarded() -> None:
    """Reading everything is how a crawler ends up downloading a video."""
    fetcher = _fetcher(
        _site(
            ROBOTS_ALLOW_ALL,
            {
                "/huge": httpx.Response(
                    200,
                    content=b"x" * 5_000_000,
                    headers={"content-type": "text/html"},
                )
            },
        )
    )

    result = await fetcher.fetch("https://example.test/huge")

    assert result.outcome is FetchOutcome.TOO_LARGE


async def test_an_http_error_is_reported_not_raised() -> None:
    fetcher = _fetcher(
        _site(ROBOTS_ALLOW_ALL, {"/missing": httpx.Response(404)})
    )

    result = await fetcher.fetch("https://example.test/missing")

    assert result.outcome is FetchOutcome.HTTP_ERROR
    assert result.status_code == 404


async def test_a_timeout_is_reported_not_raised() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS_ALLOW_ALL)
        raise httpx.TimeoutException("slow", request=request)

    fetcher = _fetcher(handler)
    result = await fetcher.fetch("https://example.test/slow")

    assert result.outcome is FetchOutcome.TIMEOUT
    assert result.error is not None


async def test_the_final_url_is_recorded_after_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS_ALLOW_ALL)
        if request.url.path == "/old":
            return httpx.Response(301, headers={"location": "https://example.test/new"})
        return httpx.Response(
            200, text=PAGE_HTML, headers={"content-type": "text/html"}
        )

    fetcher = _fetcher(handler)
    result = await fetcher.fetch("https://example.test/old")

    assert result.ok
    assert result.final_url == "https://example.test/new"


async def test_the_crawler_identifies_itself_on_every_request() -> None:
    agents: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        agents.append(request.headers.get("User-Agent"))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS_ALLOW_ALL)
        return httpx.Response(
            200, text=PAGE_HTML, headers={"content-type": "text/html"}
        )

    fetcher = _fetcher(handler)
    await fetcher.fetch("https://example.test/page")

    assert len(agents) == 2  # robots.txt and the page
    assert all(agent and "discord-workforce-discovery" in agent for agent in agents)
