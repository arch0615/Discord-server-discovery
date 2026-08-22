"""Brave Search adapter.

Every test runs against a mock transport. Tests must never call a live search
API: it costs quota, it is flaky, and it makes the suite depend on someone
else's uptime.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import httpx
import pytest

from backend.core.config import Settings
from backend.core.enums import SourceStatus
from sources.errors import (
    ProviderAuthError,
    ProviderNotConfigured,
    ProviderQuotaExceeded,
    ProviderRateLimited,
    ProviderUnavailable,
)
from sources.quota import DailyQuota
from sources.rate_limit import RateLimitPolicy
from sources.search.brave import BraveSearchProvider


def _settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "brave_search_api_key": "test-key",
        "search_requests_per_minute": 6000,
        "search_daily_request_limit": 0,
    }
    return Settings(**(base | overrides))


def _result(index: int) -> dict[str, Any]:
    return {
        "title": f"Result {index}",
        "url": f"https://example.test/{index}",
        "description": f"Snippet {index}",
    }


def _provider(handler: Any, *, settings: Settings | None = None) -> BraveSearchProvider:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = BraveSearchProvider(settings=settings or _settings(), client=client)
    provider.default_policy = RateLimitPolicy(
        requests_per_minute=6000,
        max_retries=3,
        base_backoff=timedelta(milliseconds=1),
        jitter=0.0,
    )
    provider.rate_limiter.configure(provider.name, provider.default_policy)
    return provider


def _ok(results: list[dict[str, Any]]) -> httpx.Response:
    return httpx.Response(200, json={"web": {"results": results}})


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


def test_a_provider_without_a_key_reports_itself_unconfigured() -> None:
    provider = BraveSearchProvider(settings=_settings(brave_search_api_key=""))

    assert provider.is_configured is False


async def test_searching_without_a_key_raises_not_configured() -> None:
    """Distinct from an auth error: nothing is broken, it was never set up."""
    provider = BraveSearchProvider(settings=_settings(brave_search_api_key=""))

    with pytest.raises(ProviderNotConfigured):
        await provider.search("anything")


async def test_health_reports_disabled_without_a_key() -> None:
    provider = BraveSearchProvider(settings=_settings(brave_search_api_key=""))

    health = await provider.health_check()

    assert health.status is SourceStatus.DISABLED


async def test_health_check_spends_no_quota() -> None:
    """A health check that costs quota is one an operator stops running."""
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _ok([])

    provider = _provider(handler)
    await provider.health_check()

    assert calls == 0


# ---------------------------------------------------------------------------
# Normal operation
# ---------------------------------------------------------------------------


async def test_results_are_normalised_to_the_common_shape() -> None:
    provider = _provider(lambda request: _ok([_result(1), _result(2)]))

    items = await provider.search("warehouse discord", limit=2)

    assert len(items) == 2
    assert items[0].title == "Result 1"
    assert items[0].url == "https://example.test/1"
    assert items[0].snippet == "Snippet 1"
    assert items[0].rank == 1
    assert items[1].rank == 2


async def test_the_providers_raw_payload_is_preserved() -> None:
    """Kept so a parsing change can be evaluated without re-querying."""
    provider = _provider(lambda request: _ok([_result(1)]))

    items = await provider.search("q", limit=1)

    assert items[0].raw["description"] == "Snippet 1"


async def test_the_query_and_key_are_sent_correctly() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["query"] = request.url.params.get("q")
        captured["token"] = request.headers.get("X-Subscription-Token")
        captured["agent"] = request.headers.get("User-Agent")
        return _ok([_result(1)])

    provider = _provider(handler)
    await provider.search('"warehouse worker" discord', limit=1)

    assert captured["query"] == '"warehouse worker" discord'
    assert captured["token"] == "test-key"
    # The crawler identifies itself with a contact URL on every request.
    assert "discord-workforce-discovery" in captured["agent"]


async def test_an_empty_result_set_is_not_an_error() -> None:
    provider = _provider(lambda request: _ok([]))

    assert await provider.search("nothing matches this") == []


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------


async def test_pagination_collects_across_pages() -> None:
    pages = [
        [_result(index) for index in range(20)],
        [_result(index) for index in range(20, 30)],
    ]
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        page = pages[min(calls, len(pages) - 1)]
        calls += 1
        return _ok(page)

    provider = _provider(handler)
    items = await provider.search("q", limit=30)

    assert len(items) == 30
    assert calls == 2
    # Ranks are continuous across the page boundary.
    assert [item.rank for item in items[:3]] == [1, 2, 3]
    assert items[-1].rank == 30


async def test_a_short_page_stops_paging() -> None:
    """Asking again would spend a request to receive nothing."""
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _ok([_result(index) for index in range(5)])

    provider = _provider(handler)
    items = await provider.search("q", limit=40)

    assert len(items) == 5
    assert calls == 1


async def test_a_small_limit_asks_for_only_what_is_needed() -> None:
    captured: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(int(request.url.params["count"]))
        return _ok([_result(index) for index in range(3)])

    provider = _provider(handler)
    await provider.search("q", limit=3)

    assert captured == [3]


# ---------------------------------------------------------------------------
# Error translation
# ---------------------------------------------------------------------------


async def test_rate_limit_becomes_a_rate_limited_error_with_retry_after() -> None:
    provider = _provider(lambda request: httpx.Response(429, headers={"Retry-After": "45"}))

    with pytest.raises(ProviderRateLimited) as raised:
        await provider.search("q")

    assert raised.value.retry_after == timedelta(seconds=45)
    assert provider.rate_limiter.blocked_for("brave") > 40


async def test_a_bad_key_is_not_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401)

    provider = _provider(handler)
    with pytest.raises(ProviderAuthError):
        await provider.search("q")

    assert calls == 1


async def test_a_server_error_is_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503) if calls == 1 else _ok([_result(1)])

    provider = _provider(handler)
    items = await provider.search("q", limit=1)

    assert calls == 2
    assert len(items) == 1


async def test_a_timeout_becomes_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out", request=request)

    provider = _provider(handler)
    with pytest.raises(ProviderUnavailable):
        await provider.search("q")


async def test_a_malformed_body_becomes_unavailable() -> None:
    provider = _provider(lambda request: httpx.Response(200, text="not json"))

    with pytest.raises(ProviderUnavailable):
        await provider.search("q")


async def test_an_unexpected_response_shape_yields_no_results() -> None:
    """A schema change must not crash the pipeline."""
    provider = _provider(
        lambda request: httpx.Response(200, json={"web": {"results": "surprise"}})
    )

    assert await provider.search("q") == []


# ---------------------------------------------------------------------------
# Quota (use case UC-93)
# ---------------------------------------------------------------------------


async def test_the_daily_limit_stops_further_requests() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _ok([_result(index) for index in range(20)])

    provider = _provider(handler, settings=_settings(search_daily_request_limit=2))

    await provider.search("q1", limit=20)
    await provider.search("q2", limit=20)
    with pytest.raises(ProviderQuotaExceeded):
        await provider.search("q3", limit=20)

    assert calls == 2


async def test_health_reports_rate_limited_when_the_quota_is_spent() -> None:
    provider = _provider(
        lambda request: _ok([_result(1)]),
        settings=_settings(search_daily_request_limit=1),
    )
    await provider.search("q", limit=1)

    health = await provider.health_check()

    assert health.status is SourceStatus.RATE_LIMITED


def test_quota_resets_on_a_new_day() -> None:
    quota = DailyQuota(limit=5)
    quota.consume(5, today=date(2026, 1, 1))

    assert quota.remaining(date(2026, 1, 1)) == 0
    assert quota.remaining(date(2026, 1, 2)) == 5


def test_an_unlimited_quota_never_blocks() -> None:
    quota = DailyQuota(limit=0)
    quota.consume(10_000)

    assert quota.would_exceed(1) is False
    assert quota.remaining() == -1
