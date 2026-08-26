"""Discovery job lifecycle (use cases UC-09, UC-40, UC-43).

The pipeline is a chain of stages, each queuing the next as it produces work:

    queries -> search -> crawl -> extract -> validate -> classify

Chained rather than orchestrated centrally. A central coordinator would have to
hold state for the whole run and would become a single point of failure across
minutes of external calls; letting each stage queue the next means a stage that
fails costs only its own item, and the job's progress is whatever the counters
say rather than whatever a coordinator believed.

The counters are therefore the job's real state, and they are incremented
atomically — several workers report progress on the same job concurrently.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import JobStatus, SourceType
from backend.core.errors import ConflictError, NotFoundError
from backend.core.logging import get_logger
from backend.models.discovery import DiscoveryJob, SearchQuery
from backend.repositories.occupation import OccupationRepository
from backend.schemas.discovery import DiscoveryStartRequest
from backend.services.discovery.query_service import QueryService
from sources.registry import (
    browsable_source_types,
    configured_source_types,
    searchable_source_types,
)

logger = get_logger(__name__)

#: Counter fields a stage may increment. An allowlist, so a typo in a stage
#: cannot silently write to an unrelated column.
COUNTERS = frozenset(
    {
        "queries_processed",
        "search_results",
        "pages_crawled",
        "invites_found",
        "unique_servers",
        "relevant_servers",
        "duplicates_skipped",
        "errors",
    }
)


@dataclass(frozen=True, slots=True)
class PreparedJob:
    """A job ready to run, with the queries it will execute."""

    job: DiscoveryJob
    query_ids: list[int]
    generated: int
    skipped_recent: int
    #: Sources this job will read rather than query. They produce no queries,
    #: so a job with only these has an empty query_ids and is still not idle.
    browsable_sources: tuple[SourceType, ...] = ()

    @property
    def has_work(self) -> bool:
        return bool(self.query_ids or self.browsable_sources)


class DiscoveryOrchestrator:
    """Creates and steers discovery jobs."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def prepare_all(self, request: DiscoveryStartRequest) -> list[PreparedJob]:
        """Create one job per occupation the launch named.

        A job is scoped to an occupation everywhere else in this application —
        classification scores against one, the dashboard groups by one — so a
        launch covering several produces several runs rather than one run with
        totals nobody could attribute.

        The query budget is the launch's, divided between them. Ticking five
        occupations must not quietly cost five times as much.
        """
        budget = _split_evenly(request.occupation_ids, request.max_queries)
        return [
            await self.prepare(request, occupation_id=identifier, max_queries=share)
            for identifier, share in budget.items()
        ]

    async def prepare(
        self,
        request: DiscoveryStartRequest,
        *,
        occupation_id: int | None = None,
        max_queries: int | None = None,
    ) -> PreparedJob:
        """Create one job and work out what it will search for.

        Query generation happens here rather than in a worker so the operator
        gets immediate feedback: a job that would run zero queries — because
        every one ran recently — is worth saying so at launch rather than
        completing in silence a minute later.

        ``occupation_id`` and ``max_queries`` default to the request's first
        occupation and its whole budget, so a single-occupation launch reads
        exactly as it did before.
        """
        target = occupation_id if occupation_id is not None else request.occupation_ids[0]
        query_budget = max_queries if max_queries is not None else request.max_queries

        occupation = await OccupationRepository(self.session).get(target)
        if occupation is None:
            raise NotFoundError(f"No occupation with id {target}.")
        if not occupation.active:
            raise ConflictError(
                f"{occupation.name} is inactive. Reactivate it before running "
                "discovery against it."
            )

        job = DiscoveryJob(
            status=JobStatus.QUEUED,
            occupation_id=occupation.id,
            country=request.country,
            language=request.language,
            sources=[source.value for source in request.sources],
            # The share this run was given, not the launch's total: a job
            # that reported a budget it cannot spend would be lying.
            max_queries=query_budget,
            min_relevance=request.min_relevance,
            triggered_by="manual",
        )
        self.session.add(job)
        await self.session.flush()

        service = QueryService(self.session)

        # Only sources that can answer a query and are actually configured.
        # Generating queries for a source with no credentials would queue work
        # that nothing will ever run, and report a query budget the job cannot
        # spend (use case UC-42).
        usable = configured_source_types(
            source for source in request.sources if source in searchable_source_types()
        )
        # Directories are read rather than queried, so they contribute no
        # queries — but a job that asked only for a directory still has work.
        browsable = configured_source_types(
            source for source in request.sources if source in browsable_source_types()
        )

        if not usable and not browsable:
            # Refused at launch rather than recorded as a job that completed
            # with nothing. The operator can fix the configuration and start
            # again, and no empty run is left in the history to explain later.
            names = ", ".join(source.value for source in request.sources)
            raise ConflictError(
                f"None of the selected sources ({names}) are configured and able "
                "to run queries. Add the missing credentials, or choose a "
                "different source."
            )

        due: list[SearchQuery] = []
        generated_total = 0
        skipped_total = 0

        for source_type, share in _split_budget(usable, query_budget).items():
            generated = await service.generate_for_occupation(
                occupation.id,
                country=request.country,
                language=request.language,
                source_type=source_type,
            )
            rows, _ = await service.persist(
                occupation.id,
                generated,
                country=request.country,
                language=request.language,
                source_type=source_type,
            )
            selected, skipped = service.select_due(
                rows, limit=share, force=request.force_refresh
            )

            generated_total += len(generated)
            skipped_total += skipped
            due.extend(selected)

        job.queries_total = len(due)
        await self.session.flush()

        logger.info(
            "Prepared discovery job",
            extra={
                "job_id": job.id,
                "occupation_id": occupation.id,
                "sources": [source.value for source in usable],
                "browsable": [source.value for source in browsable],
                "generated": generated_total,
                "queued": len(due),
                "skipped_recent": skipped_total,
            },
        )

        return PreparedJob(
            job=job,
            query_ids=[row.id for row in due],
            generated=generated_total,
            skipped_recent=skipped_total,
            browsable_sources=tuple(browsable),
        )

    async def mark_running(self, job: DiscoveryJob) -> None:
        job.status = JobStatus.RUNNING
        job.started_at = datetime.now(UTC)
        await self.session.flush()

    async def stop(self, job_id: int) -> DiscoveryJob:
        """Stop a running job (use case UC-43).

        Queued work is not cancelled — a task already on the broker will still
        run — but the job stops accepting new stages, and everything discovered
        so far is kept. Cancelling in-flight work would risk leaving a community
        half-written.
        """
        job = await self.session.get(DiscoveryJob, job_id)
        if job is None:
            raise NotFoundError(f"No discovery job with id {job_id}.")

        if job.status in {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.STOPPED}:
            return job

        job.status = JobStatus.STOPPED
        job.completed_at = datetime.now(UTC)
        await self.session.flush()
        logger.info("Stopped discovery job", extra={"job_id": job.id})
        return job

    async def complete_if_finished(self, job_id: int) -> DiscoveryJob | None:
        """Mark a job complete once every query has been processed.

        Called by the last stage of each item rather than polled. A job whose
        queries all reported is done, whatever happened downstream — a run where
        every page turned out to be irrelevant still completed successfully.
        """
        job = await self.session.get(DiscoveryJob, job_id)
        if job is None or job.status is not JobStatus.RUNNING:
            return job

        # Counters are written by other workers, so the session's copy may be
        # behind. Completion is decided on what the database holds.
        await self.session.refresh(job)

        if job.queries_processed < job.queries_total:
            return job

        job.status = JobStatus.COMPLETED
        job.completed_at = datetime.now(UTC)
        await self.session.flush()
        logger.info(
            "Discovery job completed",
            extra={
                "job_id": job.id,
                "unique_servers": job.unique_servers,
                "relevant_servers": job.relevant_servers,
            },
        )
        return job


def _split_evenly[T](items: list[T], total: int) -> dict[T, int]:
    """Divide a query budget across whatever it has to cover.

    Evenly, with the remainder going to the earliest entries rather than being
    dropped: a budget of 5 across 2 must spend 5, not 4. An empty list gets an
    empty plan, which the caller reports as "nothing was due" rather than
    starting work with nothing to do.

    Used twice, at different levels: a launch's budget across its occupations,
    and then each job's share across its sources.
    """
    if not items:
        return {}

    share, remainder = divmod(total, len(items))
    return {item: share + (1 if index < remainder else 0) for index, item in enumerate(items)}


def _split_budget(sources: list[SourceType], total: int) -> dict[SourceType, int]:
    """A job's budget across its sources. See _split_evenly."""
    return _split_evenly(sources, total)


async def bump(session: AsyncSession, job_id: int | None, **increments: int) -> None:
    """Add to a job's counters atomically.

    Several workers report progress on one job at the same time. Reading a
    counter, adding to it, and writing it back would lose updates under exactly
    the concurrency this pipeline is built for, so the addition happens in the
    database.
    """
    if job_id is None:
        return

    values = {
        field: getattr(DiscoveryJob, field) + amount
        for field, amount in increments.items()
        if field in COUNTERS and amount
    }
    if not values:
        return

    await session.execute(
        update(DiscoveryJob)
        .where(DiscoveryJob.id == job_id)
        # Without this the UPDATE runs but the session's own copy of the job
        # keeps its old counters, so anything reading the job afterwards in the
        # same session — completion checks, most importantly — decides against
        # stale numbers.
        .execution_options(synchronize_session="fetch")
        .values(**values)
    )
