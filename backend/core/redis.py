"""Redis connection management, caching, and distributed counters.

Redis serves three jobs here, and they are worth separating:

* **The Celery broker and result backend**, configured elsewhere but pointing
  at the same server.
* **A short-lived cache**, so repeated work inside a job is not repeated.
* **Cross-process counters and locks.** This is the important one: the daily
  quotas and rate limits enforced in-process are correct for a single worker
  and wrong for several. A fleet of four workers each allowing 30 Discord
  lookups a minute is 120 a minute, which is exactly the kind of arithmetic
  that gets an IP blocked.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import redis.asyncio as redis
from redis.asyncio.client import Redis

from backend.core.config import Settings, get_settings
from backend.core.logging import get_logger

logger = get_logger(__name__)

_client: Redis | None = None

#: Prefix on every key this application writes, so it can share a Redis
#: instance without colliding with anything else using it.
KEY_PREFIX = "wfi"


def key(*parts: str | int) -> str:
    """Build a namespaced key."""
    return ":".join([KEY_PREFIX, *(str(part) for part in parts)])


def create_client(settings: Settings | None = None) -> Redis:
    """Build a Redis client.

    ``decode_responses`` is on so callers work with strings rather than
    remembering to decode at every call site.
    """
    settings = settings or get_settings()

    # redis.from_url is untyped in the installed release; the return is a
    # Redis client and is annotated as such by this function's signature.
    client: Redis = redis.from_url(  # type: ignore[no-untyped-call]
        settings.redis_dsn,
        max_connections=settings.redis_max_connections,
        socket_timeout=settings.redis_socket_timeout_seconds,
        socket_connect_timeout=settings.redis_socket_timeout_seconds,
        decode_responses=True,
        health_check_interval=30,
    )
    return client


def get_client() -> Redis:
    """Return the process-wide client, creating it on first use."""
    global _client
    if _client is None:
        _client = create_client()
    return _client


def set_client(client: Redis | None) -> None:
    """Replace the process-wide client. Used by tests."""
    global _client
    _client = client


async def close_client() -> None:
    """Close the pool. Called on shutdown."""
    global _client
    if _client is not None:
        await _client.aclose()
        logger.info("Redis connection pool closed")
    _client = None


@dataclass(frozen=True, slots=True)
class RedisHealth:
    """Outcome of a health probe."""

    reachable: bool
    latency_ms: float | None = None
    error: str | None = None


async def check_redis_health(client: Redis | None = None) -> RedisHealth:
    """Probe Redis with a ping.

    Never raises: readiness must be able to report that Redis is down rather
    than failing itself.
    """
    started = time.perf_counter()
    try:
        await (client or get_client()).ping()
    except Exception as error:  # Broad by design: the probe must never raise.
        logger.warning("Redis health probe failed", extra={"error_type": type(error).__name__})
        # The message can name a host; the readiness payload gets a type name
        # only and the detail stays in the log.
        return RedisHealth(reachable=False, error=type(error).__name__)

    return RedisHealth(
        reachable=True, latency_ms=round((time.perf_counter() - started) * 1000, 2)
    )


# ---------------------------------------------------------------------------
# Cross-process counters
# ---------------------------------------------------------------------------


async def increment_with_expiry(
    name: str, *, ttl_seconds: int, amount: int = 1, client: Redis | None = None
) -> int:
    """Increment a counter that expires, and return its new value.

    The increment and the expiry are issued in one pipeline. Setting the expiry
    separately leaves a window where a crash between the two produces a counter
    that never expires — a daily quota stuck at its limit forever.
    """
    connection = client or get_client()
    async with connection.pipeline(transaction=True) as pipe:
        pipe.incrby(name, amount)
        pipe.expire(name, ttl_seconds, nx=True)
        results = await pipe.execute()
    return int(results[0])


async def get_counter(name: str, client: Redis | None = None) -> int:
    """Read a counter, treating an absent key as zero."""
    value = await (client or get_client()).get(name)
    try:
        return int(value) if value is not None else 0
    except (TypeError, ValueError):
        return 0


class DistributedQuota:
    """A daily budget shared across every worker.

    The in-process quota is correct for one worker and wrong for a fleet: four
    workers each allowing their own daily limit is four times the intended
    spend. This backs the same interface with Redis so the budget is the
    deployment's, not the process's.
    """

    def __init__(
        self,
        name: str,
        limit: int,
        *,
        client: Redis | None = None,
        ttl_seconds: int = 86_400,
    ) -> None:
        self.name = name
        self.limit = limit
        self.ttl_seconds = ttl_seconds
        self._client = client

    @property
    def unlimited(self) -> bool:
        return self.limit <= 0

    def _key(self, day: str) -> str:
        return key("quota", self.name, day)

    @staticmethod
    def _today() -> str:
        from datetime import UTC, datetime

        return datetime.now(UTC).strftime("%Y-%m-%d")

    async def used(self) -> int:
        if self.unlimited:
            return 0
        return await get_counter(self._key(self._today()), self._client)

    async def remaining(self) -> int:
        """Requests left today, or -1 when unlimited."""
        if self.unlimited:
            return -1
        return max(0, self.limit - await self.used())

    async def would_exceed(self, count: int = 1) -> bool:
        if self.unlimited:
            return False
        return (await self.used()) + count > self.limit

    async def consume(self, count: int = 1) -> int:
        """Record spend and return the new total.

        Counts even when over budget, so usage reporting stays truthful about
        what was actually attempted.
        """
        if self.unlimited:
            return 0
        return await increment_with_expiry(
            self._key(self._today()),
            ttl_seconds=self.ttl_seconds,
            amount=count,
            client=self._client,
        )


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------


async def cache_get(name: str, client: Redis | None = None) -> str | None:
    """Read a cached value, treating any Redis failure as a miss.

    A cache that raises is worse than no cache: an outage would take down the
    thing the cache was meant to make faster.
    """
    try:
        value = await (client or get_client()).get(key("cache", name))
    except Exception as error:
        logger.info(
            "Cache read failed; treating as a miss",
            extra={"error_type": type(error).__name__},
        )
        return None

    # decode_responses is on, but a client configured elsewhere may not have
    # it, so bytes are handled rather than assumed away.
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value) if value is not None else None


async def cache_set(
    name: str,
    value: str,
    *,
    ttl_seconds: int | None = None,
    client: Redis | None = None,
    settings: Settings | None = None,
) -> bool:
    """Write a cached value. Returns whether it was stored."""
    settings = settings or get_settings()
    try:
        await (client or get_client()).set(
            key("cache", name),
            value,
            ex=ttl_seconds or settings.cache_default_ttl_seconds,
        )
    except Exception as error:
        logger.info("Cache write failed", extra={"error_type": type(error).__name__})
        return False
    return True


@asynccontextmanager
async def distributed_lock(
    name: str,
    *,
    timeout_seconds: int = 60,
    client: Redis | None = None,
) -> AsyncIterator[bool]:
    """Hold a named lock, or report that someone else has it.

    Used for work that must not run twice concurrently — a scheduled sweep
    firing on several workers at once, for instance. The lock always expires,
    so a worker that dies holding it does not block the job forever.
    """
    connection = client or get_client()
    lock_key = key("lock", name)
    token = f"{time.time()}"

    acquired = False
    try:
        acquired = bool(await connection.set(lock_key, token, nx=True, ex=timeout_seconds))
        yield acquired
    finally:
        if acquired:
            # Only release a lock still held by this holder: a lock that
            # expired and was re-acquired elsewhere must not be deleted here.
            current: Any = await connection.get(lock_key)
            if current == token:
                await connection.delete(lock_key)
