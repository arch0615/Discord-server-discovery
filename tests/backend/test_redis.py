"""Redis-backed caching, quotas, and locks.

These run against fakeredis rather than a live server, so the suite passes on a
machine without Redis installed. What they verify is the logic — atomicity of
the counter, expiry, lock ownership — not the network round trip.
"""

from __future__ import annotations

import pytest
from fakeredis import aioredis

from backend.core.config import Settings
from backend.core.redis import (
    DistributedQuota,
    cache_get,
    cache_set,
    check_redis_health,
    distributed_lock,
    get_counter,
    increment_with_expiry,
    key,
)


@pytest.fixture
async def client() -> aioredis.FakeRedis:
    fake = aioredis.FakeRedis(decode_responses=True)
    yield fake
    await fake.aclose()


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


def test_a_url_is_assembled_from_parts() -> None:
    settings = Settings(redis_host="cache.internal", redis_port=6380, redis_db=2)

    assert settings.redis_dsn == "redis://cache.internal:6380/2"


def test_an_explicit_url_wins() -> None:
    settings = Settings(redis_host="ignored", redis_url="redis://elsewhere:6379/1")

    assert settings.redis_dsn == "redis://elsewhere:6379/1"


def test_a_password_with_reserved_characters_is_escaped() -> None:
    """An unescaped character silently corrupts the URL."""
    settings = Settings(redis_password="p@ss/word")

    dsn = settings.redis_dsn
    assert "p%40ss%2Fword" in dsn
    assert dsn.count("@") == 1


def test_keys_are_namespaced() -> None:
    """So this can share a Redis instance without colliding."""
    assert key("quota", "discord", "2026-01-01").startswith("wfi:")


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


async def test_health_reports_a_reachable_server(client: aioredis.FakeRedis) -> None:
    health = await check_redis_health(client)

    assert health.reachable is True
    assert health.latency_ms is not None


async def test_health_reports_unreachable_rather_than_raising() -> None:
    """Readiness must be able to say Redis is down without failing itself."""

    class _Broken:
        async def ping(self) -> None:
            raise ConnectionError("connection refused to cache.internal:6379")

    health = await check_redis_health(_Broken())  # type: ignore[arg-type]

    assert health.reachable is False
    assert health.latency_ms is None


async def test_health_does_not_leak_connection_details() -> None:
    class _Broken:
        async def ping(self) -> None:
            raise ConnectionError("refused to redis://user:hunter2@cache.internal")

    health = await check_redis_health(_Broken())  # type: ignore[arg-type]

    assert health.error == "ConnectionError"
    assert "hunter2" not in str(health.error)


# ---------------------------------------------------------------------------
# Counters
# ---------------------------------------------------------------------------


async def test_a_counter_increments_and_expires(client: aioredis.FakeRedis) -> None:
    await increment_with_expiry("k", ttl_seconds=60, client=client)
    await increment_with_expiry("k", ttl_seconds=60, client=client)

    assert await get_counter("k", client) == 2
    assert await client.ttl("k") > 0


async def test_the_expiry_is_set_with_the_first_increment(
    client: aioredis.FakeRedis,
) -> None:
    """Setting it separately leaves a window where a crash produces a counter
    that never expires — a daily quota stuck at its limit forever."""
    await increment_with_expiry("k", ttl_seconds=60, client=client)

    assert await client.ttl("k") > 0


async def test_a_later_increment_does_not_extend_the_window(
    client: aioredis.FakeRedis,
) -> None:
    """A daily quota must expire a day after it started, not after the last
    request."""
    await increment_with_expiry("k", ttl_seconds=100, client=client)
    first = await client.ttl("k")
    await increment_with_expiry("k", ttl_seconds=100, client=client)

    assert await client.ttl("k") <= first


async def test_an_absent_counter_reads_as_zero(client: aioredis.FakeRedis) -> None:
    assert await get_counter("never-set", client) == 0


# ---------------------------------------------------------------------------
# Distributed quota
# ---------------------------------------------------------------------------


async def test_a_quota_is_shared_across_workers(client: aioredis.FakeRedis) -> None:
    """Four workers each allowing their own daily limit is four times the
    intended spend."""
    worker_one = DistributedQuota("discord", limit=3, client=client)
    worker_two = DistributedQuota("discord", limit=3, client=client)

    await worker_one.consume()
    await worker_one.consume()
    await worker_two.consume()

    assert await worker_two.would_exceed() is True
    assert await worker_one.remaining() == 0


async def test_a_quota_reports_what_remains(client: aioredis.FakeRedis) -> None:
    quota = DistributedQuota("search", limit=10, client=client)
    await quota.consume(4)

    assert await quota.used() == 4
    assert await quota.remaining() == 6


async def test_an_unlimited_quota_never_blocks(client: aioredis.FakeRedis) -> None:
    quota = DistributedQuota("search", limit=0, client=client)
    await quota.consume(10_000)

    assert await quota.would_exceed() is False
    assert await quota.remaining() == -1


async def test_spend_over_budget_is_still_counted(client: aioredis.FakeRedis) -> None:
    """Usage reporting must stay truthful about what was attempted."""
    quota = DistributedQuota("search", limit=2, client=client)

    await quota.consume(5)

    assert await quota.used() == 5


async def test_separate_quotas_do_not_interfere(client: aioredis.FakeRedis) -> None:
    discord = DistributedQuota("discord", limit=5, client=client)
    search = DistributedQuota("search", limit=5, client=client)

    await discord.consume(5)

    assert await search.would_exceed() is False


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------


async def test_a_cached_value_round_trips(client: aioredis.FakeRedis) -> None:
    await cache_set("robots:example.test", "allow", client=client)

    assert await cache_get("robots:example.test", client) == "allow"


async def test_a_missing_key_reads_as_none(client: aioredis.FakeRedis) -> None:
    assert await cache_get("never-written", client) is None


async def test_a_cache_failure_is_a_miss_not_an_error() -> None:
    """A cache that raises is worse than no cache: an outage would take down
    the thing the cache was meant to make faster."""

    class _Broken:
        async def get(self, name: str) -> str:
            raise ConnectionError("down")

        async def set(self, *args: object, **kwargs: object) -> bool:
            raise ConnectionError("down")

    assert await cache_get("k", _Broken()) is None  # type: ignore[arg-type]
    assert await cache_set("k", "v", client=_Broken()) is False  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Locks
# ---------------------------------------------------------------------------


async def test_only_one_holder_gets_the_lock(client: aioredis.FakeRedis) -> None:
    """A scheduled sweep firing on several workers must run once."""
    async with distributed_lock("sweep", client=client) as first:
        assert first is True
        async with distributed_lock("sweep", client=client) as second:
            assert second is False


async def test_the_lock_is_released_afterwards(client: aioredis.FakeRedis) -> None:
    async with distributed_lock("sweep", client=client):
        pass

    async with distributed_lock("sweep", client=client) as acquired:
        assert acquired is True


async def test_the_lock_expires_so_a_dead_worker_cannot_hold_it_forever(
    client: aioredis.FakeRedis,
) -> None:
    async with distributed_lock("sweep", timeout_seconds=30, client=client):
        assert await client.ttl(key("lock", "sweep")) > 0


async def test_a_lock_reacquired_elsewhere_is_not_deleted(
    client: aioredis.FakeRedis,
) -> None:
    """A holder whose lock expired must not delete someone else's."""
    async with distributed_lock("sweep", client=client):
        # Simulate expiry and re-acquisition by another worker.
        await client.set(key("lock", "sweep"), "another-worker")

    assert await client.get(key("lock", "sweep")) == "another-worker"
