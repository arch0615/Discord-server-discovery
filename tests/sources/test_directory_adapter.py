"""Browsing a public Discord directory.

Every test runs against a mock transport. No test contacts a real directory:
these sites are small, and a test suite that hits them on every run is exactly
the kind of traffic that gets a crawler blocked.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

import httpx
import pytest

from backend.core.config import Settings
from backend.core.enums import SourceStatus, SourceType
from sources.crawler.robots import RobotsCache
from sources.directory.base import DirectoryAdapter, DirectoryBlocked, DirectorySite
from sources.rate_limit import RateLimitPolicy

ROBOTS_OK = "User-agent: *\nAllow: /\n"
ROBOTS_DENY = "User-agent: *\nDisallow: /servers/\n"
ROBOTS_NO_SEARCH = "User-agent: *\nContent-Signal: search=no\nAllow: /\n"

CHALLENGE = (
    "<!DOCTYPE html><html><head><title>Just a moment...</title></head>"
    "<body><script>window._cf_chl_opt={};</script></body></html>"
)

SITE = DirectorySite(
    name="example_directory",
    base_url="https://directory.test",
    listing_url="https://directory.test/servers/tag/{tag}?page={page}",
    detail_path=re.compile(r"^/servers/(?!tag/|search)[A-Za-z0-9_-]{3,}$"),
    tags=("Work",),
    max_pages=2,
)


class _Directory(DirectoryAdapter):
    site = SITE

    def tags_for(self, terms: list[str]) -> tuple[str, ...]:
        return ("Work",)


def _listing(slugs: list[str]) -> str:
    cards = "".join(f'<a href="/servers/{slug}">{slug}</a>' for slug in slugs)
    # Listing links and chrome that must not be mistaken for communities.
    return (
        f'<html><body><a href="/servers/tag/Work?page=2">Next</a>{cards}'
        '<a href="/premium">Premium</a><a href="/servers/search?q=x">Search</a>'
        "</body></html>"
    )


def _adapter(
    handler: Any, *, settings: Settings | None = None, robots_body: str = ROBOTS_OK
) -> _Directory:
    def routed(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots_body)
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(routed))
    robots = RobotsCache(settings=settings or Settings(), client=client)
    adapter = _Directory(
        settings=settings or Settings(),
        client=client,
        robots=robots,
    )
    adapter.default_policy = RateLimitPolicy(
        requests_per_minute=6000,
        max_retries=2,
        base_backoff=timedelta(milliseconds=1),
        jitter=0.0,
    )
    adapter.rate_limiter.configure(adapter.target, adapter.default_policy)
    return adapter


# ---------------------------------------------------------------------------
# Reading a listing
# ---------------------------------------------------------------------------


async def test_community_links_are_collected(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = _adapter(lambda _r: httpx.Response(200, text=_listing(["alpha", "beta"])))

    items = await adapter.browse(limit=10)

    assert [item.url for item in items] == [
        "https://directory.test/servers/alpha",
        "https://directory.test/servers/beta",
    ]
    assert all(item.source_type is SourceType.DIRECTORY for item in items)
    await adapter.close()


async def test_listing_and_chrome_links_are_not_mistaken_for_communities() -> None:
    """A tag page and a search page are listings, not communities."""
    adapter = _adapter(lambda _r: httpx.Response(200, text=_listing(["alpha"])))

    items = await adapter.browse(limit=10)

    assert [item.url for item in items] == ["https://directory.test/servers/alpha"]
    await adapter.close()


async def test_the_same_community_on_two_pages_is_returned_once() -> None:
    adapter = _adapter(lambda _r: httpx.Response(200, text=_listing(["alpha", "alpha"])))

    items = await adapter.browse(limit=10)

    assert len(items) == 1
    await adapter.close()


async def test_browsing_stops_at_the_limit() -> None:
    adapter = _adapter(
        lambda _r: httpx.Response(200, text=_listing([f"s{i}" for i in range(40)]))
    )

    items = await adapter.browse(limit=5)

    assert len(items) == 5
    await adapter.close()


async def test_an_empty_page_ends_the_tag() -> None:
    """Asking for the next page would spend a request to receive nothing."""
    pages = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal pages
        pages += 1
        return httpx.Response(200, text="<html><body>no results</body></html>")

    adapter = _adapter(handler)
    assert await adapter.browse(limit=10) == []
    assert pages == 1
    await adapter.close()


async def test_results_record_where_they_came_from() -> None:
    """Attribution has to survive to the server record."""
    adapter = _adapter(lambda _r: httpx.Response(200, text=_listing(["alpha"])))

    item = (await adapter.browse(limit=1))[0]

    assert item.raw["directory"] == "example_directory"
    assert item.raw["tag"] == "Work"
    assert item.raw["listing_url"].startswith("https://directory.test/servers/tag/Work")
    await adapter.close()


# ---------------------------------------------------------------------------
# Permission
# ---------------------------------------------------------------------------


async def test_robots_txt_is_obeyed() -> None:
    """A disallowed listing is not fetched at all."""
    fetched = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal fetched
        fetched += 1
        return httpx.Response(200, text=_listing(["alpha"]))

    adapter = _adapter(handler, robots_body=ROBOTS_DENY)

    assert await adapter.browse(limit=10) == []
    assert fetched == 0, "a disallowed URL was fetched anyway"
    await adapter.close()


async def test_a_content_signal_of_search_no_stops_the_browse() -> None:
    """The site said its content may not be catalogued, so it is not."""
    adapter = _adapter(
        lambda _r: httpx.Response(200, text=_listing(["alpha"])),
        robots_body=ROBOTS_NO_SEARCH,
    )

    with pytest.raises(DirectoryBlocked):
        await adapter.browse(limit=10)

    health = await adapter.health_check()
    assert health.status is SourceStatus.DISABLED
    await adapter.close()


async def test_robots_txt_is_fetched_once_for_rules_and_signals() -> None:
    """One robots.txt request per origin is the polite number."""
    robots_calls = 0

    def routed(request: httpx.Request) -> httpx.Response:
        nonlocal robots_calls
        if request.url.path == "/robots.txt":
            robots_calls += 1
            return httpx.Response(200, text=ROBOTS_OK)
        return httpx.Response(200, text=_listing(["alpha"]))

    client = httpx.AsyncClient(transport=httpx.MockTransport(routed))
    adapter = _Directory(
        settings=Settings(),
        client=client,
        robots=RobotsCache(settings=Settings(), client=client),
    )
    adapter.default_policy = RateLimitPolicy(
        requests_per_minute=6000, base_backoff=timedelta(milliseconds=1), jitter=0.0
    )
    adapter.rate_limiter.configure(adapter.target, adapter.default_policy)

    await adapter.browse(limit=1)
    await adapter.health_check()

    assert robots_calls == 1
    await adapter.close()


# ---------------------------------------------------------------------------
# Anti-abuse challenges
# ---------------------------------------------------------------------------


async def test_a_challenge_stops_the_adapter_rather_than_being_retried() -> None:
    """Retrying a challenge is how a polite crawler becomes an impolite one."""
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(403, text=CHALLENGE)

    adapter = _adapter(handler)

    with pytest.raises(DirectoryBlocked):
        await adapter.browse(limit=10)

    assert attempts == 1, "the adapter retried a challenge"
    await adapter.close()


async def test_a_challenge_disables_the_adapter_for_the_rest_of_the_run() -> None:
    """Having been told no once, it does not go back and ask again."""
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(403, text=CHALLENGE)

    adapter = _adapter(handler)

    with pytest.raises(DirectoryBlocked):
        await adapter.browse(limit=10)
    with pytest.raises(DirectoryBlocked):
        await adapter.browse(limit=10)

    assert attempts == 1

    health = await adapter.health_check()
    assert health.status is SourceStatus.DISABLED
    assert "challenge" in (health.detail or "").lower()
    await adapter.close()


async def test_a_challenge_is_not_retryable() -> None:
    """No amount of repetition turns a refusal into permission."""
    assert DirectoryBlocked("blocked", provider="x").retryable is False


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


async def test_health_reports_the_configured_tags() -> None:
    adapter = _adapter(lambda _r: httpx.Response(200, text=_listing([])))

    health = await adapter.health_check()

    assert health.status is SourceStatus.HEALTHY
    assert "1 tags configured" in (health.detail or "")
    await adapter.close()


async def test_health_does_not_read_a_listing() -> None:
    listings = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal listings
        listings += 1
        return httpx.Response(200, text=_listing(["alpha"]))

    adapter = _adapter(handler)
    await adapter.health_check()

    assert listings == 0
    await adapter.close()


# ---------------------------------------------------------------------------
# Tag selection, per concrete directory
# ---------------------------------------------------------------------------


def test_discords_com_maps_an_occupation_onto_its_own_vocabulary() -> None:
    """These sites categorise by interest; the mapping is between vocabularies."""
    from sources.directory.discords_com import DiscordsComDirectory

    tags = DiscordsComDirectory(settings=Settings()).tags_for(
        ["Nursing Assistant", "cna", "patient care"]
    )

    assert "Support" in tags
    # The general tags always run: a niche occupation is likelier to appear in
    # a broad community than to have a tag of its own.
    assert {"Career", "Business", "Community"} <= set(tags)


def test_discords_com_never_repeats_a_tag() -> None:
    """A repeated tag would read the same listing twice."""
    from sources.directory.discords_com import DiscordsComDirectory

    tags = DiscordsComDirectory(settings=Settings()).tags_for(
        ["Warehouse Worker", "retail sales", "job", "career", "hiring"]
    )

    assert len(tags) == len(set(tags))


def test_discordservers_com_falls_back_to_its_general_categories() -> None:
    """It has no occupational vocabulary at all, so most work lands there."""
    from sources.directory.discordservers_com import DiscordserversComDirectory

    tags = DiscordserversComDirectory(settings=Settings()).tags_for(
        ["Warehouse Worker", "forklift"]
    )

    assert tags == ("community", "social", "hangout")


def test_a_matched_category_leads_the_general_ones() -> None:
    from sources.directory.discordservers_com import DiscordserversComDirectory

    tags = DiscordserversComDirectory(settings=Settings()).tags_for(
        ["Crypto Trader", "investing"]
    )

    assert tags[0] == "crypto"


def test_every_registered_directory_declares_what_it_needs() -> None:
    """A site config with no tags would browse nothing and report success."""
    from sources.registry import directories

    for adapter in directories():
        assert adapter.site.tags, f"{adapter.name} has no tags configured"
        assert adapter.site.listing_url.count("{tag}") == 1
        assert adapter.site.max_pages >= 1
