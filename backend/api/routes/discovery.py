"""Discovery job endpoints (use cases UC-09, UC-40, UC-43, UC-74)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query, status
from kombu.exceptions import KombuError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import DbSession, RequireAdmin, RequireResearcher
from backend.core.enums import JobStatus, SourceType
from backend.core.errors import ExternalServiceError, NotFoundError
from backend.core.logging import get_logger
from backend.models.discovery import DiscoveryJob
from backend.models.occupation import Occupation
from backend.repositories.base import Repository
from backend.schemas.common import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, Page
from backend.schemas.discovery import DiscoveryJobRead, DiscoveryStartRequest
from backend.services.discovery.orchestrator import DiscoveryOrchestrator

logger = get_logger(__name__)
router = APIRouter(prefix="/discovery", tags=["discovery"])


class _JobRepository(Repository[DiscoveryJob]):
    model = DiscoveryJob


async def _to_read(session: AsyncSession, job: DiscoveryJob) -> DiscoveryJobRead:
    """Attach the occupation's name, which the job stores only by id."""
    name = None
    if job.occupation_id is not None:
        name = (
            await session.execute(
                select(Occupation.name).where(Occupation.id == job.occupation_id)
            )
        ).scalar_one_or_none()

    return DiscoveryJobRead(
        id=job.id,
        status=job.status,
        occupation_id=job.occupation_id,
        occupation_name=name,
        country=job.country,
        language=job.language,
        sources=[SourceType(entry) for entry in (job.sources or [])],
        started_at=job.started_at,
        completed_at=job.completed_at,
        queries_total=job.queries_total,
        queries_processed=job.queries_processed,
        search_results=job.search_results,
        pages_crawled=job.pages_crawled,
        invites_found=job.invites_found,
        unique_servers=job.unique_servers,
        relevant_servers=job.relevant_servers,
        duplicates_skipped=job.duplicates_skipped,
        errors=job.errors,
    )


@router.post(
    "/start",
    response_model=list[DiscoveryJobRead],
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start a discovery run for each occupation named",
    responses={
        404: {"description": "No such occupation"},
        409: {"description": "The occupation is inactive"},
        502: {"description": "The task queue is unreachable"},
    },
)
async def start_discovery(
    payload: DiscoveryStartRequest, session: DbSession, _user: RequireAdmin
) -> list[DiscoveryJobRead]:
    """Launch discovery, one run per occupation named (use case UC-09).

    Queries are generated synchronously so the operator learns immediately how
    many will run — including the case where none are due because they all ran
    recently, which is worth saying at launch rather than a minute later.
    Executing them happens in the background.

    A launch naming several occupations produces several runs, because a job is
    scoped to one occupation everywhere else: classification scores against
    one, the dashboard groups by one, and a combined job would report totals
    nobody could attribute or stop selectively. They share the query budget
    rather than multiplying it.

    Every run is prepared and committed before any work is dispatched. Half a
    launch — some occupations started, others not — would be worse than none,
    and much harder to reason about afterwards.
    """
    orchestrator = DiscoveryOrchestrator(session)
    prepared = await orchestrator.prepare_all(payload)

    for entry in prepared:
        if not entry.has_work:
            entry.job.status = JobStatus.COMPLETED
            entry.job.completed_at = datetime.now(UTC)
            entry.job.last_error = (
                f"No queries were due. {entry.skipped_recent} ran recently; "
                "enable force refresh to run them again."
            )

    # Committed before anything is enqueued: a worker may pick a query up
    # immediately, and it reads the row from its own session.
    await session.commit()

    from sources.registry import directory_names
    from workers.discovery.directories import browse_directory
    from workers.discovery.search import run_query

    runnable = [entry for entry in prepared if entry.has_work]

    try:
        for entry in runnable:
            job = entry.job
            for query_id in entry.query_ids:
                run_query.delay(query_id, job.id)

            # Directories are read rather than queried, so they are dispatched
            # directly. One task per directory: one being blocked or slow must
            # not hold up the others.
            if SourceType.DIRECTORY in entry.browsable_sources:
                for name in directory_names():
                    browse_directory.delay(name, job.occupation_id, job.id)
    except (OSError, KombuError) as exc:
        # Every run is failed, not just the one that was mid-dispatch. A launch
        # that half-started would leave some jobs reporting progress they will
        # never make, and the broker being unreachable affects all of them.
        for entry in runnable:
            entry.job.status = JobStatus.FAILED
            entry.job.completed_at = datetime.now(UTC)
            entry.job.last_error = f"Could not reach the task queue: {exc}"
        await session.commit()

        ids = [entry.job.id for entry in runnable]
        logger.error("discovery.enqueue_failed", extra={"job_ids": ids, "error": str(exc)})
        raise ExternalServiceError(
            "The task queue is unreachable, so no work was started. "
            f"{'Discovery job' if len(ids) == 1 else 'Discovery jobs'} "
            f"{', '.join(str(i) for i in ids)} recorded as failed."
        ) from exc

    for entry in runnable:
        await orchestrator.mark_running(entry.job)

    await session.commit()
    return [await _to_read(session, entry.job) for entry in prepared]


@router.get("/jobs", response_model=Page[DiscoveryJobRead], summary="List jobs")
async def list_jobs(
    session: DbSession,
    _user: RequireResearcher,
    job_status: Annotated[
        JobStatus | None, Query(alias="status", description="Filter by job state")
    ] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
) -> Page[DiscoveryJobRead]:
    """Job history, newest first (use case UC-74)."""
    repo = _JobRepository(session)
    # id is a stable tiebreaker: created_at is the transaction timestamp, so
    # jobs written together share one and would otherwise order at random.
    statement = select(DiscoveryJob).order_by(
        DiscoveryJob.created_at.desc(), DiscoveryJob.id.desc()
    )
    if job_status is not None:
        statement = statement.where(DiscoveryJob.status == job_status)

    rows, total = await repo.paginate(statement, page=page, page_size=page_size)
    return Page[DiscoveryJobRead].build(
        items=[await _to_read(session, row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/jobs/{job_id}",
    response_model=DiscoveryJobRead,
    summary="Get a job",
    responses={404: {"description": "No such job"}},
)
async def get_job(
    job_id: int, session: DbSession, _user: RequireResearcher
) -> DiscoveryJobRead:
    """One job's live progress (use cases UC-40, UC-41)."""
    job = await session.get(DiscoveryJob, job_id)
    if job is None:
        raise NotFoundError(f"No discovery job with id {job_id}.")

    # Counters are written by workers, so the session's copy may be behind.
    await session.refresh(job)
    return await _to_read(session, job)


@router.post(
    "/jobs/{job_id}/stop",
    response_model=DiscoveryJobRead,
    summary="Stop a job",
    responses={404: {"description": "No such job"}},
)
async def stop_job(job_id: int, session: DbSession, _user: RequireAdmin) -> DiscoveryJobRead:
    """Stop a running job (use case UC-43).

    Work already on the queue still runs — cancelling it mid-flight would risk
    leaving a community half-written — but the job stops accepting new stages
    and everything discovered so far is kept.
    """
    job = await DiscoveryOrchestrator(session).stop(job_id)
    await session.commit()
    return await _to_read(session, job)
