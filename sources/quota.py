"""Daily request budgets for paid or metered sources.

A discovery job can generate hundreds of queries. Without a ceiling, one
misconfigured run spends a month's quota in an afternoon (use case UC-93).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from backend.core.logging import get_logger

logger = get_logger(__name__)


@dataclass
class DailyQuota:
    """Counts requests against a per-day ceiling.

    In-process and reset by date. A multi-process deployment needs this backed
    by Redis so workers share one budget; the interface is the same either way,
    and that swap lands with the Redis phase.
    """

    limit: int
    _day: date = field(default_factory=lambda: datetime.now(UTC).date())
    _used: int = 0

    @property
    def unlimited(self) -> bool:
        return self.limit <= 0

    def _roll(self, today: date | None = None) -> None:
        current = today or datetime.now(UTC).date()
        if current != self._day:
            self._day = current
            self._used = 0

    def used(self, today: date | None = None) -> int:
        self._roll(today)
        return self._used

    def remaining(self, today: date | None = None) -> int:
        self._roll(today)
        if self.unlimited:
            return -1
        return max(0, self.limit - self._used)

    def would_exceed(self, count: int = 1, today: date | None = None) -> bool:
        """Whether spending ``count`` requests would breach the ceiling."""
        self._roll(today)
        if self.unlimited:
            return False
        return self._used + count > self.limit

    def consume(self, count: int = 1, today: date | None = None) -> None:
        """Record spent requests.

        Counts even when over budget, so usage reporting stays truthful about
        what was actually attempted.
        """
        self._roll(today)
        self._used += count
