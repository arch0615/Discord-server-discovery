"""Scheduled housekeeping (use cases UC-54, UC-84).

These are the tasks nobody triggers: they run on a timer and keep the system
honest between discovery runs. The most important is stuck-job recovery — a job
that crashed mid-run stays "running" forever otherwise, and an operator watching
the dashboard has no way to tell it apart from one that is simply slow.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import InviteStatus, JobStatus
from backend.core.logging import get_logger
from backend.models.discovery import DiscoveryJob, SearchResult
from backend.models.logs import CrawlerLog
from backend.models.server import DiscordInvite
from sources.discord.validator import next_check_at
from workers.app import celery_app
from workers.base import TaskResult, with_session

logger = get_logger(__name__)

#: A job with no progress for this long is treated as dead. Generous, because a
#: large discovery run can legitimately go quiet while a slow source is being
#: waited on — declaring it dead too early would kill working jobs.
STUCK_JOB_TIMEOUT = timedelta(hours=6)

#: Crawler logs older than this are removed. They are diagnostic, and a busy
#: installation writes one row per fetched page.
CRAWLER_LOG_RETENTION = timedelta(days=30)


async def recover_stuck_jobs_for(
    session: AsyncSession,
    *,
    max_idle: timedelta = STUCK_JOB_TIMEOUT,
    now: datetime | None = None,
) -> TaskResult:
    """Fail jobs that stopped making progress (use case UC-84).

    A crashed job otherwise stays "running" forever, and an operator cannot
    distinguish it from one that is slow. Marking it failed is honest and lets
    the dashboard's failed-job count mean something.
    """
    moment = now or datetime.now(UTC)
    cutoff = moment - max_idle

    stuck = (
        (
            await session.execute(
                select(DiscoveryJob).where(
                    DiscoveryJob.status.in_([JobStatus.RUNNING, JobStatus.QUEUED]),
                    DiscoveryJob.updated_at < cutoff,
                )
            )
        )
        .scalars()
        .all()
    )

    for job in stuck:
        job.status = JobStatus.FAILED
        job.completed_at = moment
        job.last_error = (
            f"No progress for {max_idle.total_seconds() / 3600:.0f} hours; "
            "presumed stopped. Discovered data is unaffected."
        )
        logger.warning("Recovered a stuck discovery job", extra={"job_id": job.id})

    await session.flush()
    return TaskResult(
        ok=True,
        counts={"recovered": len(stuck)},
        ids=[job.id for job in stuck],
    )


async def retry_unknown_invites_for(session: AsyncSession, *, limit: int = 200) -> TaskResult:
    """Schedule invites whose status was never resolved.

    An invite left unknown usually means a rate limit or an outage rather than
    anything about the invite, so it is worth another attempt — but scheduled,
    not retried immediately.
    """
    now = datetime.now(UTC)

    stranded = (
        (
            await session.execute(
                select(DiscordInvite)
                .where(
                    DiscordInvite.status == InviteStatus.UNKNOWN,
                    DiscordInvite.next_check_at.is_(None),
                )
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )

    for invite in stranded:
        invite.next_check_at = next_check_at(
            InviteStatus.UNKNOWN, attempts=invite.check_attempts, now=now
        )

    await session.flush()
    return TaskResult(ok=True, counts={"scheduled": len(stranded)}, ids=[])


async def prune_old_logs_for(
    session: AsyncSession,
    *,
    retention: timedelta = CRAWLER_LOG_RETENTION,
    now: datetime | None = None,
) -> TaskResult:
    """Delete crawler logs past their retention window.

    A busy installation writes one row per fetched page. The logs are
    diagnostic, so keeping them indefinitely trades disk for information nobody
    reads.
    """
    cutoff = (now or datetime.now(UTC)) - retention

    result = await session.execute(delete(CrawlerLog).where(CrawlerLog.created_at < cutoff))
    removed = _rows_affected(result)

    await session.flush()
    return TaskResult(ok=True, counts={"deleted": int(removed)}, ids=[])


async def prune_unprocessed_results_for(
    session: AsyncSession,
    *,
    retention: timedelta = timedelta(days=14),
    now: datetime | None = None,
) -> TaskResult:
    """Delete search results that were never crawled.

    Results belonging to a job that failed are never picked up again; keeping
    them makes the table grow without ever being read. Processed results are
    kept, since they are the evidence a classification was based on.
    """
    cutoff = (now or datetime.now(UTC)) - retention

    result = await session.execute(
        delete(SearchResult).where(
            SearchResult.processed.is_(False),
            SearchResult.discovered_at < cutoff,
        )
    )
    removed = _rows_affected(result)

    await session.flush()
    return TaskResult(ok=True, counts={"deleted": int(removed)}, ids=[])


async def pipeline_health_for(session: AsyncSession) -> TaskResult:
    """Report where work is accumulating.

    A backlog in one stage is the signal that something upstream is failing —
    thousands of uncrawled results means search is outrunning the crawler, and
    thousands of unknown invites means validation is rate limited.
    """
    unprocessed = (
        await session.execute(
            select(func.count())
            .select_from(SearchResult)
            .where(SearchResult.processed.is_(False))
        )
    ).scalar_one()

    unknown_invites = (
        await session.execute(
            select(func.count())
            .select_from(DiscordInvite)
            .where(DiscordInvite.status == InviteStatus.UNKNOWN)
        )
    ).scalar_one()

    running_jobs = (
        await session.execute(
            select(func.count())
            .select_from(DiscoveryJob)
            .where(DiscoveryJob.status == JobStatus.RUNNING)
        )
    ).scalar_one()

    counts = {
        "unprocessed_results": int(unprocessed),
        "unknown_invites": int(unknown_invites),
        "running_jobs": int(running_jobs),
    }
    logger.info("Pipeline health", extra=counts)
    return TaskResult(ok=True, counts=counts, ids=[])


# ---------------------------------------------------------------------------
# Celery entry points
# ---------------------------------------------------------------------------


def _rows_affected(result: object) -> int:
    """Rows a DELETE touched.

    rowcount lives on the cursor result rather than the base Result type, so it
    is read defensively — a driver that does not report it should give zero,
    not raise.
    """
    return int(getattr(result, "rowcount", 0) or 0)


async def run_once[T](
    name: str, work: Callable[[], Awaitable[T]], *, hold_seconds: int = 300
) -> T | None:
    """Run a scheduled sweep on one worker only, or not at all.

    Beat can fire while a previous run is still going, and several beat
    instances exist during a rolling deployment. Without a lock the same sweep
    runs twice — and for a sweep that queues work, that means queueing all of
    it twice. Returns None when another worker holds the lock.
    """
    from backend.core.redis import distributed_lock

    async with distributed_lock(name, timeout_seconds=hold_seconds) as held:
        if not held:
            logger.info("Sweep already running elsewhere; skipping", extra={"sweep": name})
            return None
        return await work()


@celery_app.task(name="workers.maintenance.recover_stuck_jobs")
def recover_stuck_jobs() -> dict[str, Any]:
    """Celery entry point for :func:`recover_stuck_jobs_for`."""
    return with_session(recover_stuck_jobs_for).to_dict()


@celery_app.task(name="workers.maintenance.retry_unknown_invites")
def retry_unknown_invites() -> dict[str, Any]:
    """Celery entry point for :func:`retry_unknown_invites_for`.

    Guarded by a lock: this schedules validation work, and scheduling it twice
    doubles the request budget it will consume.
    """

    async def _work(session: AsyncSession) -> TaskResult:
        result = await run_once(
            "retry-unknown-invites", lambda: retry_unknown_invites_for(session)
        )
        return (
            result
            if result is not None
            else TaskResult(ok=True, counts={"skipped_locked": 1}, ids=[])
        )

    return with_session(_work).to_dict()


@celery_app.task(name="workers.maintenance.prune_old_logs")
def prune_old_logs() -> dict[str, Any]:
    """Celery entry point for :func:`prune_old_logs_for`."""
    return with_session(prune_old_logs_for).to_dict()


@celery_app.task(name="workers.maintenance.prune_unprocessed_results")
def prune_unprocessed_results() -> dict[str, Any]:
    """Celery entry point for :func:`prune_unprocessed_results_for`."""
    return with_session(prune_unprocessed_results_for).to_dict()


@celery_app.task(name="workers.maintenance.pipeline_health")
def pipeline_health() -> dict[str, Any]:
    """Celery entry point for :func:`pipeline_health_for`."""
    return with_session(pipeline_health_for).to_dict()
