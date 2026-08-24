"""Shared scaffolding for pipeline tasks.

Two concerns are handled here so no individual task has to remember them:

* **Transactions.** Each task owns one, committed on success and rolled back on
  failure. A task that half-committed its work and then retried would apply the
  first half twice.
* **Idempotency.** Tasks are acknowledged after completion, so a worker killed
  mid-task returns the task to the queue and it runs again. Every task in this
  pipeline must therefore be safe to run twice, and the helpers here are built
  around that rather than assuming it.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.database import session_scope
from backend.core.logging import get_logger
from workers.app import run_async

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class TaskResult:
    """What a pipeline task produced.

    Returned as a plain mapping over the wire, since only JSON crosses the
    broker.
    """

    ok: bool
    #: Stage-specific counters, e.g. {"invites_found": 3}.
    counts: dict[str, int]
    #: Ids produced, for a caller that chains the next stage.
    ids: list[int]
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "counts": self.counts,
            "ids": self.ids,
            "error": self.error,
        }

    @classmethod
    def empty(cls, error: str | None = None) -> TaskResult:
        return cls(ok=error is None, counts={}, ids=[], error=error)


def with_session[T](operation: Callable[[AsyncSession], Awaitable[T]]) -> T:
    """Run one async unit of work in its own transaction.

    Commits on success, rolls back on any exception, and always closes. A task
    that raises therefore leaves no partial writes behind for its retry to
    duplicate.
    """

    async def _run() -> T:
        async with session_scope() as session:
            return await operation(session)

    return run_async(_run())
