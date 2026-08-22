"""Rate limiting and retry behaviour.

These are the behaviours that keep this system from being something a source
operator has to block.
"""

from __future__ import annotations

import asyncio
import time
from datetime import timedelta

import pytest

from backend.core.enums import SourceStatus, SourceType
from sources.base import ProviderHealth, SearchProvider, SearchResultItem
from sources.errors import (
    ProviderAuthError,
    ProviderRateLimited,
    ProviderUnavailable,
)
from sources.rate_limit import RateLimiter, RateLimitPolicy

# ---------------------------------------------------------------------------
# Policy arithmetic
# ---------------------------------------------------------------------------


def test_interval_is_derived_from_the_rate() -> None:
    assert RateLimitPolicy(requests_per_minute=60).min_interval_seconds == 1.0
    assert RateLimitPolicy(requests_per_minute=30).min_interval_seconds == 2.0


def test_an_unlimited_policy_imposes_no_interval() -> None:
    assert RateLimitPolicy(requests_per_minute=0).min_interval_seconds == 0.0


def test_backoff_grows_exponentially() -> None:
    policy = RateLimitPolicy(base_backoff=timedelta(seconds=1), jitter=0.0)

    assert policy.backoff_for(1) == pytest.approx(1.0)
    assert policy.backoff_for(2) == pytest.approx(2.0)
    assert policy.backoff_for(3) == pytest.approx(4.0)


def test_backoff_is_capped() -> None:
    policy = RateLimitPolicy(
        base_backoff=timedelta(seconds=1), max_backoff=timedelta(seconds=5), jitter=0.0
    )

    assert policy.backoff_for(10) == pytest.approx(5.0)


def test_jitter_desynchronises_workers() -> None:
    """Without jitter, workers released together re-collide on the next tick."""
    policy = RateLimitPolicy(base_backoff=timedelta(seconds=1), jitter=0.5)

    waits = {policy.backoff_for(1) for _ in range(20)}

    assert len(waits) > 1
    assert all(1.0 <= wait <= 1.5 for wait in waits)


# ---------------------------------------------------------------------------
# Limiter
# ---------------------------------------------------------------------------


async def test_requests_are_spaced_to_the_configured_rate() -> None:
    limiter = RateLimiter()
    # 600/minute keeps the test fast while still being a measurable interval.
    limiter.configure("t", RateLimitPolicy(requests_per_minute=600, jitter=0.0))

    started = time.monotonic()
    for _ in range(3):
        await limiter.acquire("t")
    elapsed = time.monotonic() - started

    # Two gaps of 0.1s between three requests.
    assert elapsed >= 0.18


async def test_an_explicit_block_is_honoured() -> None:
    limiter = RateLimiter()
    limiter.configure("t", RateLimitPolicy(requests_per_minute=6000, jitter=0.0))
    limiter.block("t", timedelta(milliseconds=200))

    started = time.monotonic()
    await limiter.acquire("t")
    elapsed = time.monotonic() - started

    assert elapsed >= 0.18


def test_blocking_never_shortens_an_existing_block() -> None:
    limiter = RateLimiter()
    limiter.block("t", timedelta(seconds=30))
    limiter.block("t", timedelta(seconds=1))

    assert limiter.blocked_for("t") > 25


def test_failures_accumulate_and_reset_on_success() -> None:
    limiter = RateLimiter()

    assert limiter.record_failure("t") == 1
    assert limiter.record_failure("t") == 2
    limiter.record_success("t")

    assert limiter.failure_count("t") == 0


async def test_concurrency_is_capped() -> None:
    limiter = RateLimiter()
    limiter.configure(
        "t", RateLimitPolicy(requests_per_minute=6000, max_concurrent=2, jitter=0.0)
    )
    peak = 0
    active = 0

    async def worker() -> None:
        nonlocal peak, active
        async with limiter.slot("t"):
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.05)
            active -= 1

    await asyncio.gather(*(worker() for _ in range(6)))

    assert peak <= 2


# ---------------------------------------------------------------------------
# Adapter retry machinery
# ---------------------------------------------------------------------------


class _StubProvider(SearchProvider):
    name = "stub"
    source_type = SourceType.SEARCH_ENGINE
    default_policy = RateLimitPolicy(
        requests_per_minute=6000,
        max_retries=3,
        base_backoff=timedelta(milliseconds=1),
        jitter=0.0,
    )

    def __init__(self, behaviour: list[object]) -> None:
        super().__init__()
        self.behaviour = behaviour
        self.calls = 0

    @property
    def is_configured(self) -> bool:
        return True

    async def health_check(self) -> ProviderHealth:
        return ProviderHealth(name=self.name, status=SourceStatus.HEALTHY)

    def normalise_result(self, raw: dict[str, object], rank: int) -> SearchResultItem:
        return SearchResultItem(
            title=str(raw.get("title")),
            url=str(raw["url"]),
            snippet=None,
            rank=rank,
            source_type=self.source_type,
            raw=dict(raw),
        )

    async def _attempt(self) -> str:
        outcome = self.behaviour[min(self.calls, len(self.behaviour) - 1)]
        self.calls += 1
        if isinstance(outcome, Exception):
            raise outcome
        return str(outcome)

    async def search(
        self, query: str, *, limit: int = 20, offset: int = 0
    ) -> list[SearchResultItem]:
        del query, limit, offset
        return []

    async def run(self) -> str:
        return await self._guarded("search", self._attempt)


async def test_a_retryable_failure_is_retried_then_succeeds() -> None:
    provider = _StubProvider([ProviderUnavailable("down"), "ok"])

    assert await provider.run() == "ok"
    assert provider.calls == 2


async def test_a_non_retryable_failure_is_not_retried() -> None:
    """Hammering a provider over a bad API key helps nobody."""
    provider = _StubProvider([ProviderAuthError("bad key")])

    with pytest.raises(ProviderAuthError):
        await provider.run()

    assert provider.calls == 1


async def test_retries_stop_at_the_configured_limit() -> None:
    provider = _StubProvider([ProviderUnavailable("down")])

    with pytest.raises(ProviderUnavailable):
        await provider.run()

    assert provider.calls == 3


async def test_a_providers_retry_after_instruction_blocks_the_target() -> None:
    """Ignoring an explicit retry-after is what turns a limit into a ban."""
    provider = _StubProvider(
        [ProviderRateLimited("slow down", retry_after=timedelta(seconds=30))]
    )

    with pytest.raises(ProviderRateLimited):
        await provider.run()

    assert provider.rate_limiter.blocked_for("stub") > 25


async def test_a_long_block_fails_fast_rather_than_parking_a_worker() -> None:
    """A thirty-second hold must not be slept through inside the call."""
    provider = _StubProvider(
        [ProviderRateLimited("slow down", retry_after=timedelta(seconds=30))]
    )

    started = time.monotonic()
    with pytest.raises(ProviderRateLimited):
        await provider.run()
    elapsed = time.monotonic() - started

    assert elapsed < 1.0
    # Only one attempt: retrying would have meant waiting out the block.
    assert provider.calls == 1
    # The block survives, so the scheduler comes back later.
    assert provider.rate_limiter.blocked_for("stub") > 25


async def test_a_short_block_is_still_waited_out() -> None:
    """A brief hold is cheaper to absorb than to reschedule."""
    provider = _StubProvider(
        [
            ProviderRateLimited("slow down", retry_after=timedelta(milliseconds=1)),
            "ok",
        ]
    )

    assert await provider.run() == "ok"
    assert provider.calls == 2


async def test_a_success_clears_the_failure_streak() -> None:
    provider = _StubProvider([ProviderUnavailable("down"), "ok"])

    await provider.run()

    assert provider.rate_limiter.failure_count("stub") == 0
