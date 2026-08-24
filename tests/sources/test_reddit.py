"""Reddit discovery adapter.

Every test runs against a mock transport. Nothing here contacts Reddit: doing
so would spend the app's rate limit, depend on someone else's uptime, and make
the suite's behaviour depend on what happens to be posted today.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import httpx
import pytest

from backend.core.config import Settings
from backend.core.enums import SourceStatus, SourceType
from sources.errors import (
    ProviderAuthError,
    ProviderNotConfigured,
    ProviderQuotaExceeded,
    ProviderRateLimited,
    ProviderUnavailable,
)
from sources.rate_limit import RateLimitPolicy
from sources.reddit.auth import TokenProvider, user_agent
from sources.reddit.search import RedditSearchProvider

TOKEN_PATH = "/api/v1/access_token"


def _settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "reddit_client_id": "test-id",
        "reddit_client_secret": "test-secret",
        "reddit_requests_per_minute": 6000,
        "reddit_daily_request_limit": 0,
    }
    return Settings(**(base | overrides))


def _post(index: int, **overrides: Any) -> dict[str, Any]:
    base = {
        "title": f"Is there a Discord for this job? {index}",
        "permalink": f"/r/warehouse/comments/{index}/thread/",
        "url": f"https://www.reddit.com/r/warehouse/comments/{index}/thread/",
        "selftext": f"Yes — discord.gg/invite{index}",
        "subreddit": "warehouse",
        "score": 40 - index,
    }
    return base | overrides


def _listing(posts: list[dict[str, Any]], after: str | None = None) -> dict[str, Any]:
    return {
        "kind": "Listing",
        "data": {
            "after": after,
            "children": [{"kind": "t3", "data": post} for post in posts],
        },
    }


def _provider(handler: Any, *, settings: Settings | None = None) -> RedditSearchProvider:
    """An adapter wired to a mock transport, with waiting turned off."""
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = RedditSearchProvider(settings=settings or _settings(), client=client)
    provider.default_policy = RateLimitPolicy(
        requests_per_minute=6000,
        max_retries=3,
        base_backoff=timedelta(milliseconds=1),
        jitter=0.0,
    )
    provider.rate_limiter.configure(provider.target, provider.default_policy)
    return provider


def _authenticating(listing_response: Any) -> Any:
    """A handler that issues a token and then answers listings."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == TOKEN_PATH:
            return httpx.Response(200, json={"access_token": "token-1", "expires_in": 3600})
        return listing_response(request)

    return handler


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


async def test_an_unconfigured_adapter_refuses_rather_than_returning_nothing() -> None:
    """ "Not set up" and "found nothing" are different facts."""
    provider = RedditSearchProvider(settings=_settings(reddit_client_id=""))

    assert provider.is_configured is False
    with pytest.raises(ProviderNotConfigured):
        await provider.search("warehouse discord")


async def test_an_unconfigured_adapter_reports_disabled_not_failing() -> None:
    provider = RedditSearchProvider(settings=_settings(reddit_client_secret=""))

    health = await provider.health_check()

    assert health.status is SourceStatus.DISABLED
    assert "REDDIT_CLIENT_ID" in (health.detail or "")


def test_the_user_agent_identifies_the_app_and_its_author() -> None:
    """Reddit throttles generic agents harder and asks to be able to make contact."""
    assert user_agent(_settings(reddit_username="someone")) == (
        "python:discord-workforce-discovery:0.1 (by /u/someone)"
    )
    # Still specific without a username, which is the part that matters most.
    assert user_agent(_settings()) == "python:discord-workforce-discovery:0.1"


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


async def test_a_token_is_fetched_once_and_reused() -> None:
    """Re-authenticating per request would waste half the rate limit."""
    token_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal token_calls
        if request.url.path == TOKEN_PATH:
            token_calls += 1
            return httpx.Response(200, json={"access_token": "token-1", "expires_in": 3600})
        return httpx.Response(200, json=_listing([_post(1)]))

    provider = _provider(handler)
    await provider.search("warehouse discord", limit=1)
    await provider.search("delivery discord", limit=1)

    assert token_calls == 1


async def test_bad_credentials_are_not_retried_as_an_outage() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == TOKEN_PATH:
            return httpx.Response(401, json={"error": "invalid_client"})
        return httpx.Response(200, json=_listing([]))

    with pytest.raises(ProviderAuthError):
        await _provider(handler).search("warehouse discord")


async def test_a_rejected_token_is_discarded_before_the_retry() -> None:
    """Replaying a credential Reddit already refused would fail the same way."""
    tokens_issued = 0
    listings = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal tokens_issued, listings
        if request.url.path == TOKEN_PATH:
            tokens_issued += 1
            return httpx.Response(
                200, json={"access_token": f"token-{tokens_issued}", "expires_in": 3600}
            )
        listings += 1
        if listings == 1:
            return httpx.Response(401, json={"message": "Unauthorized"})
        return httpx.Response(200, json=_listing([_post(1)]))

    results = await _provider(handler).search("warehouse discord", limit=1)

    assert tokens_issued == 2, "the retry replayed the rejected token"
    assert len(results) == 1


async def test_a_token_close_to_expiry_is_refreshed_early() -> None:
    """A token that lapses mid-flight fails a request that had already begun."""
    token = TokenProvider(_settings())
    from sources.reddit.auth import Token

    token._token = Token(value="old", expires_at=0.0)

    assert token._token.is_usable() is False


# ---------------------------------------------------------------------------
# Searching
# ---------------------------------------------------------------------------


async def test_results_are_normalised_onto_the_common_shape() -> None:
    provider = _provider(
        _authenticating(lambda _r: httpx.Response(200, json=_listing([_post(1)])))
    )

    results = await provider.search("warehouse discord", limit=5)

    assert len(results) == 1
    assert results[0].source_type is SourceType.REDDIT
    assert results[0].title.startswith("Is there a Discord")
    assert results[0].rank == 1


async def test_the_url_is_the_discussion_not_the_outbound_link() -> None:
    """The invite and its context live in the thread, not at the link target."""
    post = _post(1, url="https://some-company.example/careers")
    provider = _provider(
        _authenticating(lambda _r: httpx.Response(200, json=_listing([post])))
    )

    results = await provider.search("warehouse discord", limit=1)

    assert results[0].url == "https://www.reddit.com/r/warehouse/comments/1/thread/"


async def test_the_post_body_becomes_the_snippet() -> None:
    """The body is where the invite is; carrying it avoids a second fetch."""
    provider = _provider(
        _authenticating(lambda _r: httpx.Response(200, json=_listing([_post(7)])))
    )

    results = await provider.search("warehouse discord", limit=1)

    assert results[0].snippet == "Yes — discord.gg/invite7"


async def test_a_link_post_falls_back_to_its_destination() -> None:
    """An empty snippet would tell the classifier less than the URL does."""
    post = _post(1, selftext="", url="https://example.test/community")
    provider = _provider(
        _authenticating(lambda _r: httpx.Response(200, json=_listing([post])))
    )

    results = await provider.search("warehouse discord", limit=1)

    assert results[0].snippet == "https://example.test/community"


async def test_paging_follows_the_cursor() -> None:
    """Reddit pages by an opaque cursor, not by offset."""
    seen_cursors: list[str | None] = []

    def listings(request: httpx.Request) -> httpx.Response:
        after = request.url.params.get("after")
        seen_cursors.append(after)
        if after is None:
            return httpx.Response(
                200, json=_listing([_post(i) for i in range(100)], after="t3_100")
            )
        return httpx.Response(200, json=_listing([_post(i) for i in range(100, 120)]))

    results = await _provider(_authenticating(listings)).search("warehouse", limit=120)

    assert seen_cursors == [None, "t3_100"]
    assert len(results) == 120


async def test_paging_stops_when_reddit_has_no_more() -> None:
    """A missing cursor means asking again spends a request to get the same page."""
    calls = 0

    def listings(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_listing([_post(1)], after=None))

    results = await _provider(_authenticating(listings)).search("warehouse", limit=50)

    assert calls == 1
    assert len(results) == 1


async def test_an_offset_skips_forward_rather_than_being_ignored() -> None:
    """The interface is shared with offset-based providers."""

    def listings(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_listing([_post(i) for i in range(10)]))

    results = await _provider(_authenticating(listings)).search("warehouse", limit=3, offset=4)

    assert [result.title for result in results] == [_post(i)["title"] for i in (4, 5, 6)]


async def test_subreddit_scoping_is_restricted_to_those_subreddits() -> None:
    """Without restrict_sr Reddit silently searches all of Reddit."""
    seen: dict[str, str] = {}

    def listings(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["restrict"] = request.url.params.get("restrict_sr", "")
        return httpx.Response(200, json=_listing([_post(1)]))

    provider = _provider(
        _authenticating(listings),
        settings=_settings(reddit_default_subreddits=["warehouse", "FASCAmazon"]),
    )
    await provider.search("discord", limit=1)

    assert seen["path"] == "/r/warehouse+FASCAmazon/search"
    assert seen["restrict"] == "true"


async def test_an_unscoped_search_does_not_claim_to_be_restricted() -> None:
    seen: dict[str, str] = {}

    def listings(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["restrict"] = request.url.params.get("restrict_sr", "")
        return httpx.Response(200, json=_listing([_post(1)]))

    await _provider(_authenticating(listings)).search("discord", limit=1)

    assert seen["path"] == "/search"
    assert seen["restrict"] == "false"


# ---------------------------------------------------------------------------
# Failure handling
# ---------------------------------------------------------------------------


async def test_a_rate_limit_carries_reddits_own_reset() -> None:
    """Ignoring a provider's retry instruction is what turns a limit into a ban."""

    def listings(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"x-ratelimit-reset": "45"}, json={})

    with pytest.raises(ProviderRateLimited) as raised:
        await _provider(_authenticating(listings)).search("warehouse")

    assert raised.value.retry_after == timedelta(seconds=45)


async def test_a_server_error_is_reported_as_unavailable() -> None:
    def listings(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={})

    with pytest.raises(ProviderUnavailable):
        await _provider(_authenticating(listings)).search("warehouse")


async def test_a_forbidden_response_is_not_retried() -> None:
    """A missing scope is our configuration, not an outage to hammer."""
    calls = 0

    def listings(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(403, json={})

    with pytest.raises(ProviderAuthError):
        await _provider(_authenticating(listings)).search("warehouse")

    assert calls == 1


async def test_a_malformed_listing_does_not_crash_the_adapter() -> None:
    """Reddit's envelope has changed before; a shape change is not a traceback."""

    def listings(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": True})

    assert await _provider(_authenticating(listings)).search("warehouse") == []


async def test_a_non_json_body_is_reported_as_unavailable() -> None:
    def listings(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>we are down</html>")

    with pytest.raises(ProviderUnavailable):
        await _provider(_authenticating(listings)).search("warehouse")


async def test_the_daily_budget_is_enforced_before_the_request() -> None:
    """A runaway job must not spend a day's limit in an afternoon (use case UC-93)."""
    provider = _provider(
        _authenticating(lambda _r: httpx.Response(200, json=_listing([_post(1)]))),
        settings=_settings(reddit_daily_request_limit=1),
    )
    provider.quota.consume()

    with pytest.raises(ProviderQuotaExceeded):
        await provider.search("warehouse")


async def test_health_reports_the_remaining_budget() -> None:
    provider = _provider(
        _authenticating(lambda _r: httpx.Response(200, json=_listing([]))),
        settings=_settings(reddit_daily_request_limit=10),
    )

    health = await provider.health_check()

    assert health.status is SourceStatus.HEALTHY
    assert "10 requests remaining" in (health.detail or "")


async def test_health_does_not_spend_a_request() -> None:
    """A health check that costs quota is one an operator learns not to run."""
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_listing([]))

    await _provider(handler).health_check()

    assert calls == 0
