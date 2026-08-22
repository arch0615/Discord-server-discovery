"""The interface every discovery source implements.

Sources are deliberately uniform and deliberately isolated. A source that
changes its HTML, starts rate limiting, or disappears entirely must be
replaceable on its own, and its failure must never fail a whole discovery job
(specification section 57, use case UC-42).
"""

from __future__ import annotations

import abc
import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from backend.core.enums import SourceStatus, SourceType
from backend.core.logging import get_logger
from sources.errors import ProviderError, ProviderRateLimited
from sources.rate_limit import RateLimiter, RateLimitPolicy

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class SearchResultItem:
    """One normalised result.

    Every adapter returns this shape regardless of what the underlying source
    looks like, so the pipeline downstream never branches on which source a
    result came from.
    """

    title: str | None
    url: str
    snippet: str | None
    rank: int
    source_type: SourceType
    #: The provider's untouched payload, kept so a parsing change can be
    #: evaluated against real responses without re-querying.
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ProviderHealth:
    """A source's current operational state (use case UC-60)."""

    name: str
    status: SourceStatus
    detail: str | None = None
    checked_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class RateLimitedClient:
    """Outbound calls under a rate limit, with retries.

    Shared by discovery sources and by the Discord invite validator. The
    validator is not a discovery source — it finds nothing — but it makes
    outbound calls that need exactly this treatment, and making it pretend to
    be a source just to inherit the behaviour would be worse than sharing it.
    """

    #: Stable identifier used in configuration, logs, and health reporting.
    name: str
    #: Default limits. An operator can override these per target.
    default_policy: RateLimitPolicy = RateLimitPolicy()
    #: Limiter key. Defaults to the name; override when several callers must
    #: share one bucket, as Discord's per-IP limits require.
    limiter_key: str | None = None

    def __init__(self, rate_limiter: RateLimiter | None = None) -> None:
        self.rate_limiter = rate_limiter or RateLimiter()
        self.rate_limiter.configure(self.target, self.default_policy)

    @property
    def target(self) -> str:
        """The rate limiter key this caller queues behind."""
        return self.limiter_key or self.name

    async def close(self) -> None:
        """Release any held resources. Safe to call more than once.

        A concrete no-op rather than abstract: most callers hold nothing, and
        forcing every one to write an empty override adds noise without safety.
        """
        return None

    async def _guarded[T](self, operation: str, call: Callable[[], Awaitable[T]]) -> T:
        """Run one outbound call under the rate limit, with retries.

        Retryable failures back off exponentially with jitter. Non-retryable
        failures propagate immediately rather than being hammered.

        A provider's own retry-after instruction is recorded as a block on the
        target, and honouring it is not optional — ignoring it is what turns a
        temporary limit into a ban. But it is not waited out *inline*: a
        thirty-second hold would park a worker doing nothing, and any other
        call to the same target would queue behind it. When the remaining block
        is longer than our own backoff would have been, the call fails fast and
        the block stays in place, so the scheduler retries later while the
        worker moves on.
        """
        policy = self.rate_limiter.policy_for(self.target)
        last_error: ProviderError | None = None

        for attempt in range(1, policy.max_retries + 1):
            await self.rate_limiter.acquire(self.target)

            try:
                async with self.rate_limiter.slot(self.target):
                    result = await call()
            except ProviderError as error:
                last_error = error

                if isinstance(error, ProviderRateLimited) and error.retry_after:
                    self.rate_limiter.block(self.target, error.retry_after)

                failures = self.rate_limiter.record_failure(self.target)
                logger.warning(
                    "Outbound call failed",
                    extra={
                        "source": self.name,
                        "operation": operation,
                        "attempt": attempt,
                        "retryable": error.retryable,
                        "failure_streak": failures,
                        "error_type": type(error).__name__,
                    },
                )

                if not error.retryable or attempt >= policy.max_retries:
                    raise

                backoff = policy.backoff_for(attempt)
                blocked = self.rate_limiter.blocked_for(self.target)
                if blocked > backoff:
                    logger.info(
                        "Target blocked longer than backoff; deferring rather "
                        "than holding the worker",
                        extra={
                            "source": self.name,
                            "operation": operation,
                            "blocked_seconds": round(blocked, 1),
                        },
                    )
                    raise

                await asyncio.sleep(backoff)
                continue

            self.rate_limiter.record_success(self.target)
            return result

        raise last_error if last_error else RuntimeError("retry loop exhausted")


class SourceAdapter(RateLimitedClient, abc.ABC):
    """Common behaviour for every discovery source."""

    #: Which kind of source this is, for attribution on discovered servers.
    source_type: SourceType

    @property
    @abc.abstractmethod
    def is_configured(self) -> bool:
        """Whether this source has what it needs to run.

        A source without credentials is skipped by a discovery job rather than
        reported as failing — nothing is broken, it simply was not set up.
        """

    @abc.abstractmethod
    async def health_check(self) -> ProviderHealth:
        """Report the source's current state without doing real work."""


class SearchProvider(SourceAdapter):
    """A source that answers text queries with ranked results.

    Search engines implement this. Sources that are crawled rather than queried
    implement SourceAdapter directly.
    """

    @abc.abstractmethod
    async def search(
        self, query: str, *, limit: int = 20, offset: int = 0
    ) -> list[SearchResultItem]:
        """Run one query and return normalised results.

        Implementations raise ProviderError subclasses rather than returning an
        empty list on failure — "no results" and "the provider is down" are
        different facts, and a discovery job needs to tell them apart.
        """

    @abc.abstractmethod
    def normalise_result(self, raw: dict[str, Any], rank: int) -> SearchResultItem:
        """Convert one provider-shaped result into the common shape."""
