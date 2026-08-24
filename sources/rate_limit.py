"""Per-target rate limiting.

Every outbound request the system makes goes through a limiter. This is not an
optimisation — it is the difference between a research tool and something a
source operator has to block (specification section 30).

Three behaviours matter:

* **A steady ceiling**, so a burst of workers cannot collectively exceed what
  one source was promised.
* **Jitter**, so many workers released at once do not re-synchronise into a
  thundering herd on the next tick.
* **Honouring an explicit instruction.** When a provider says "retry after 30
  seconds", waiting 30 seconds is the whole job.
"""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from datetime import timedelta

from backend.core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class RateLimitPolicy:
    """Limits for one target."""

    #: Sustained request ceiling.
    requests_per_minute: int = 20
    #: How many requests may run at once.
    max_concurrent: int = 2
    #: Attempts before giving up on a retryable failure.
    max_retries: int = 3
    #: First backoff step; doubles per attempt.
    base_backoff: timedelta = timedelta(seconds=1)
    #: Ceiling on a single backoff wait.
    max_backoff: timedelta = timedelta(seconds=60)
    #: Random fraction added to each wait, to desynchronise workers.
    jitter: float = 0.25

    @property
    def min_interval_seconds(self) -> float:
        """Seconds that must elapse between two requests."""
        if self.requests_per_minute <= 0:
            return 0.0
        return float(60.0 / self.requests_per_minute)

    def backoff_for(self, attempt: int) -> float:
        """Seconds to wait before retry ``attempt`` (1-based)."""
        exponential = self.base_backoff.total_seconds() * (2 ** max(0, attempt - 1))
        capped = min(exponential, self.max_backoff.total_seconds())
        # random is fine here: jitter is scheduling noise, not a secret.
        return float(capped * (1 + random.random() * self.jitter))  # noqa: S311


@dataclass
class _TargetState:
    """Mutable limiter state for one target."""

    last_request_at: float = 0.0
    blocked_until: float = 0.0
    failure_count: int = 0
    semaphore: asyncio.Semaphore | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class RateLimiter:
    """Async rate limiter, keyed by target name.

    One instance is shared by everything talking to the same targets, so the
    ceiling applies across workers rather than per worker.
    """

    def __init__(self, default_policy: RateLimitPolicy | None = None) -> None:
        self._default = default_policy or RateLimitPolicy()
        self._policies: dict[str, RateLimitPolicy] = {}
        self._state: dict[str, _TargetState] = {}

    def configure(self, target: str, policy: RateLimitPolicy) -> None:
        """Set the policy for one target."""
        self._policies[target] = policy

    def policy_for(self, target: str) -> RateLimitPolicy:
        return self._policies.get(target, self._default)

    def _state_for(self, target: str) -> _TargetState:
        state = self._state.get(target)
        if state is None:
            state = _TargetState()
            state.semaphore = asyncio.Semaphore(self.policy_for(target).max_concurrent)
            self._state[target] = state
        return state

    def block(self, target: str, duration: timedelta) -> None:
        """Stop issuing requests to a target for a while.

        Called when a provider returns an explicit retry-after, or when repeated
        failures suggest backing off entirely (use case UC-60).
        """
        state = self._state_for(target)
        state.blocked_until = max(
            state.blocked_until, time.monotonic() + duration.total_seconds()
        )
        logger.info(
            "Rate limiter blocking target",
            extra={"target": target, "seconds": round(duration.total_seconds(), 1)},
        )

    def blocked_for(self, target: str) -> float:
        """Seconds remaining on a block, or 0."""
        return max(0.0, self._state_for(target).blocked_until - time.monotonic())

    def record_failure(self, target: str) -> int:
        """Count a failure and return the running total."""
        state = self._state_for(target)
        state.failure_count += 1
        return state.failure_count

    def record_success(self, target: str) -> None:
        """Clear the failure streak after a successful request."""
        self._state_for(target).failure_count = 0

    def failure_count(self, target: str) -> int:
        return self._state_for(target).failure_count

    async def acquire(self, target: str) -> None:
        """Wait until a request to ``target`` may proceed.

        Blocks for whatever is longest: an active block, or the gap needed to
        stay under the sustained ceiling.
        """
        policy = self.policy_for(target)
        state = self._state_for(target)

        async with state.lock:
            now = time.monotonic()

            wait = 0.0
            if state.blocked_until > now:
                wait = state.blocked_until - now

            elapsed = now - state.last_request_at
            if elapsed < policy.min_interval_seconds:
                wait = max(wait, policy.min_interval_seconds - elapsed)

            if wait > 0:
                # Jitter spreads workers that were released together.
                jittered = wait * (1 + random.random() * policy.jitter)  # noqa: S311
                await asyncio.sleep(jittered)

            state.last_request_at = time.monotonic()

    def slot(self, target: str) -> asyncio.Semaphore:
        """Concurrency guard for a target. Use as an async context manager."""
        state = self._state_for(target)
        if state.semaphore is None:
            # _state_for always builds one. An assert would have said so and
            # would also have disappeared under python -O, turning this into
            # an unguarded None used as a context manager.
            raise RuntimeError(f"Rate limiter state for {target!r} has no concurrency guard.")
        return state.semaphore

    def reset(self, target: str | None = None) -> None:
        """Clear state. Used by tests and by an operator re-enabling a source."""
        if target is None:
            self._state.clear()
        else:
            self._state.pop(target, None)
