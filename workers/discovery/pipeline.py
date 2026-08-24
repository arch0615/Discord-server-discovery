"""Starting and finishing a discovery run (use cases UC-09, UC-40, UC-43)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import SourceType
from backend.core.logging import get_logger
from backend.models.discovery import DiscoveryJob
from backend.schemas.discovery import DiscoveryStartRequest
from backend.services.discovery.orchestrator import DiscoveryOrchestrator
from sources.registry import directory_names
from workers.app import celery_app
from workers.base import TaskResult, with_session
from workers.discovery.directories import browse_directory
from workers.discovery.search import run_query

logger = get_logger(__name__)


async def start_discovery_for(session: AsyncSession, payload: dict[str, Any]) -> TaskResult:
    """Create a job, generate its queries, and release the first stage.

    From here the pipeline runs itself: each stage queues the next as it
    produces work. That means a stage failing costs only its own item rather
    than the run, and the job's progress is whatever its counters say rather
    than whatever a coordinator believed.
    """
    request = DiscoveryStartRequest.model_validate(payload)
    orchestrator = DiscoveryOrchestrator(session)

    prepared = await orchestrator.prepare(request)
    job = prepared.job

    if not prepared.has_work:
        # Nothing to do, and worth saying so rather than completing silently:
        # every query this occupation would run was executed recently.
        from datetime import UTC, datetime

        from backend.core.enums import JobStatus

        job.status = JobStatus.COMPLETED
        job.completed_at = datetime.now(UTC)
        job.last_error = (
            f"No queries were due. {prepared.skipped_recent} ran recently; "
            "use force_refresh to run them again."
        )
        await session.flush()
        return TaskResult(
            ok=True,
            counts={
                "generated": prepared.generated,
                "queued": 0,
                "skipped_recent": prepared.skipped_recent,
            },
            ids=[job.id],
        )

    await orchestrator.mark_running(job)

    for query_id in prepared.query_ids:
        run_query.delay(query_id, job.id)

    directories = 0
    if SourceType.DIRECTORY in prepared.browsable_sources:
        for name in directory_names():
            browse_directory.delay(name, job.occupation_id, job.id)
            directories += 1

    return TaskResult(
        ok=True,
        counts={
            "generated": prepared.generated,
            "queued": len(prepared.query_ids),
            "directories": directories,
            "skipped_recent": prepared.skipped_recent,
        },
        ids=[job.id],
    )


async def finalise_jobs_for(session: AsyncSession) -> TaskResult:
    """Close jobs whose queries have all been processed.

    Checked on a timer rather than by the last stage. Stages run out of order
    and can fail, so "the last one to finish closes the job" leaves a job open
    forever whenever the genuinely last item is the one that failed.
    """
    from sqlalchemy import select

    from backend.core.enums import JobStatus

    running = (
        (
            await session.execute(
                select(DiscoveryJob).where(DiscoveryJob.status == JobStatus.RUNNING)
            )
        )
        .scalars()
        .all()
    )

    orchestrator = DiscoveryOrchestrator(session)
    completed = 0
    for job in running:
        result = await orchestrator.complete_if_finished(job.id)
        if result is not None and result.status is JobStatus.COMPLETED:
            completed += 1

    return TaskResult(ok=True, counts={"completed": completed}, ids=[])


@celery_app.task(name="workers.discovery.start")
def start_discovery(payload: dict[str, Any]) -> dict[str, Any]:
    """Celery entry point for :func:`start_discovery_for`."""
    return with_session(lambda session: start_discovery_for(session, payload)).to_dict()


@celery_app.task(name="workers.discovery.finalise_jobs")
def finalise_jobs() -> dict[str, Any]:
    """Celery entry point for :func:`finalise_jobs_for`."""
    return with_session(finalise_jobs_for).to_dict()
