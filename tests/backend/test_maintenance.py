"""Scheduled housekeeping (use cases UC-54, UC-84)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import InviteStatus, JobStatus, SourceType
from backend.models.discovery import DiscoveryJob, SearchResult
from backend.models.logs import CrawlerLog
from backend.models.server import DiscordInvite, DiscordServer
from workers.maintenance.tasks import (
    pipeline_health_for,
    prune_old_logs_for,
    prune_unprocessed_results_for,
    recover_stuck_jobs_for,
    retry_unknown_invites_for,
)
from workers.queues import queue_names
from workers.schedule import build_schedule

# ---------------------------------------------------------------------------
# Stuck job recovery (use case UC-84)
# ---------------------------------------------------------------------------


async def test_a_job_with_no_progress_is_marked_failed(
    db_session: AsyncSession,
) -> None:
    """A crashed job otherwise stays "running" forever, and an operator cannot
    tell it apart from one that is slow."""
    job = DiscoveryJob(status=JobStatus.RUNNING)
    db_session.add(job)
    await db_session.flush()
    job.updated_at = datetime.now(UTC) - timedelta(hours=12)
    await db_session.flush()

    result = await recover_stuck_jobs_for(db_session)

    assert result.counts["recovered"] == 1
    assert job.status is JobStatus.FAILED
    assert job.last_error is not None
    assert job.completed_at is not None


async def test_a_recently_active_job_is_left_alone(db_session: AsyncSession) -> None:
    """A large run can legitimately go quiet while a slow source is waited on."""
    job = DiscoveryJob(status=JobStatus.RUNNING)
    db_session.add(job)
    await db_session.flush()

    result = await recover_stuck_jobs_for(db_session)

    assert result.counts["recovered"] == 0
    assert job.status is JobStatus.RUNNING


async def test_a_completed_job_is_never_touched(db_session: AsyncSession) -> None:
    job = DiscoveryJob(status=JobStatus.COMPLETED)
    db_session.add(job)
    await db_session.flush()
    job.updated_at = datetime.now(UTC) - timedelta(days=30)
    await db_session.flush()

    await recover_stuck_jobs_for(db_session)

    assert job.status is JobStatus.COMPLETED


async def test_recovery_does_not_discard_what_the_job_found(
    db_session: AsyncSession,
) -> None:
    """The job failed; the communities it discovered did not."""
    job = DiscoveryJob(status=JobStatus.RUNNING, unique_servers=42)
    db_session.add(job)
    await db_session.flush()
    job.updated_at = datetime.now(UTC) - timedelta(hours=12)
    await db_session.flush()

    await recover_stuck_jobs_for(db_session)

    assert job.unique_servers == 42


# ---------------------------------------------------------------------------
# Stranded invites
# ---------------------------------------------------------------------------


async def _invite(session: AsyncSession, code: str, **fields: object) -> DiscordInvite:
    server = DiscordServer(name=f"Server {code}", keyword_score=0, relevance_score=0)
    session.add(server)
    await session.flush()
    invite = DiscordInvite(
        server_id=server.id,
        invite_code=code,
        invite_url=f"https://discord.gg/{code}",
        **fields,  # type: ignore[arg-type]
    )
    session.add(invite)
    await session.flush()
    return invite


async def test_an_invite_left_unknown_is_scheduled_for_another_attempt(
    db_session: AsyncSession,
) -> None:
    """Unknown usually means a rate limit, not something about the invite."""
    invite = await _invite(db_session, "stranded", status=InviteStatus.UNKNOWN)
    assert invite.next_check_at is None

    result = await retry_unknown_invites_for(db_session)

    assert result.counts["scheduled"] == 1
    assert invite.next_check_at is not None


async def test_an_invite_already_scheduled_is_not_rescheduled(
    db_session: AsyncSession,
) -> None:
    when = datetime.now(UTC) + timedelta(days=3)
    invite = await _invite(
        db_session, "scheduled", status=InviteStatus.UNKNOWN, next_check_at=when
    )

    await retry_unknown_invites_for(db_session)

    assert invite.next_check_at == when


async def test_a_resolved_invite_is_not_rescheduled(db_session: AsyncSession) -> None:
    invite = await _invite(db_session, "valid1", status=InviteStatus.VALID)

    result = await retry_unknown_invites_for(db_session)

    assert result.counts["scheduled"] == 0
    assert invite.next_check_at is None


# ---------------------------------------------------------------------------
# Pruning
# ---------------------------------------------------------------------------


async def test_old_crawler_logs_are_removed(db_session: AsyncSession) -> None:
    """A busy installation writes one row per fetched page."""
    old = CrawlerLog(source_type=SourceType.SEARCH_ENGINE, url="https://old.test", status="ok")
    recent = CrawlerLog(
        source_type=SourceType.SEARCH_ENGINE, url="https://new.test", status="ok"
    )
    db_session.add_all([old, recent])
    await db_session.flush()
    old.created_at = datetime.now(UTC) - timedelta(days=90)
    await db_session.flush()

    result = await prune_old_logs_for(db_session)

    assert result.counts["deleted"] == 1
    remaining = (await db_session.execute(select(CrawlerLog.url))).scalars().all()
    assert list(remaining) == ["https://new.test"]


async def test_uncrawled_results_from_a_dead_job_are_removed(
    db_session: AsyncSession,
) -> None:
    """They are never picked up again, so keeping them only grows the table."""
    job = DiscoveryJob()
    db_session.add(job)
    await db_session.flush()

    stale = SearchResult(
        job_id=job.id,
        source_type=SourceType.SEARCH_ENGINE,
        url="https://stale.test",
        processed=False,
    )
    db_session.add(stale)
    await db_session.flush()
    stale.discovered_at = datetime.now(UTC) - timedelta(days=60)
    await db_session.flush()

    result = await prune_unprocessed_results_for(db_session)

    assert result.counts["deleted"] == 1


async def test_processed_results_are_kept(db_session: AsyncSession) -> None:
    """They are the evidence a classification was based on."""
    job = DiscoveryJob()
    db_session.add(job)
    await db_session.flush()

    kept = SearchResult(
        job_id=job.id,
        source_type=SourceType.SEARCH_ENGINE,
        url="https://kept.test",
        processed=True,
    )
    db_session.add(kept)
    await db_session.flush()
    kept.discovered_at = datetime.now(UTC) - timedelta(days=60)
    await db_session.flush()

    result = await prune_unprocessed_results_for(db_session)

    assert result.counts["deleted"] == 0


async def test_recent_results_are_kept(db_session: AsyncSession) -> None:
    job = DiscoveryJob()
    db_session.add(job)
    await db_session.flush()
    db_session.add(
        SearchResult(
            job_id=job.id,
            source_type=SourceType.SEARCH_ENGINE,
            url="https://recent.test",
            processed=False,
        )
    )
    await db_session.flush()

    result = await prune_unprocessed_results_for(db_session)

    assert result.counts["deleted"] == 0


# ---------------------------------------------------------------------------
# Pipeline health
# ---------------------------------------------------------------------------


async def test_backlogs_are_reported(db_session: AsyncSession) -> None:
    """A backlog in one stage is the signal that something upstream is failing."""
    job = DiscoveryJob(status=JobStatus.RUNNING)
    db_session.add(job)
    await db_session.flush()
    db_session.add(
        SearchResult(
            job_id=job.id,
            source_type=SourceType.SEARCH_ENGINE,
            url="https://waiting.test",
            processed=False,
        )
    )
    await _invite(db_session, "unknown1", status=InviteStatus.UNKNOWN)
    await db_session.flush()

    result = await pipeline_health_for(db_session)

    assert result.counts["unprocessed_results"] == 1
    assert result.counts["unknown_invites"] == 1
    assert result.counts["running_jobs"] == 1


# ---------------------------------------------------------------------------
# Schedule
# ---------------------------------------------------------------------------


def test_every_scheduled_task_names_a_queue() -> None:
    """Without one it lands on the default queue, which may have no worker —
    a schedule that silently does nothing is worse than one that fails."""
    for name, entry in build_schedule().items():
        assert "queue" in entry["options"], name
        assert entry["options"]["queue"] in queue_names(), name


def test_every_scheduled_task_expires() -> None:
    """A worker outage otherwise produces a thundering backlog on recovery."""
    for name, entry in build_schedule().items():
        assert entry["options"]["expires"] > 0, name


def test_revalidation_runs_often_enough_to_spread_the_load() -> None:
    """Hourly with a bounded batch spreads requests instead of producing one
    large daily burst — the limit is Discord's tolerance, not our throughput."""
    entry = build_schedule()["revalidate-due-invites"]

    assert entry["schedule"] <= timedelta(hours=6)


def test_the_schedule_only_references_registered_tasks() -> None:
    """A typo would produce a schedule entry that fails on every firing."""
    from workers.app import celery_app

    celery_app.loader.import_default_modules()
    registered = set(celery_app.tasks)

    for name, entry in build_schedule().items():
        assert entry["task"] in registered, name
