"""Running search queries (use case UC-11)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.logging import get_logger
from backend.models.discovery import SearchQuery
from backend.services.discovery.orchestrator import bump
from backend.services.discovery.query_service import QueryService
from backend.services.discovery.search_service import SearchService, run_query_safely
from sources.registry import provider_for
from workers.app import celery_app
from workers.base import TaskResult, with_session
from workers.crawler.crawl import fetch_page
from workers.retries import policy

logger = get_logger(__name__)


@celery_app.task(
    name="workers.discovery.search.run_query",
    bind=True,
    # Two rather than the default three: a query is paid, and a provider that
    # failed twice is not usually one more attempt away from answering.
    **policy(max_retries=2),
)
def run_query(self: Any, query_id: int, job_id: int | None = None) -> dict[str, Any]:
    """Execute one stored search query and persist its results.

    Idempotent by way of the search-result table: a URL already stored for this
    job is skipped, so a task that runs twice adds nothing the second time.

    A provider failure is recorded rather than raised. One source failing must
    not fail a discovery job (use case UC-42), and Celery retrying a query that
    failed because the provider is rate limited would only spend more quota
    against a closed door.
    """
    del self
    return with_session(lambda session: run_query_for(session, query_id, job_id)).to_dict()


async def run_query_for(
    session: AsyncSession, query_id: int, job_id: int | None = None
) -> TaskResult:
    """The task's logic, callable directly.

    Lifted out of the task so it can be exercised without a Celery worker and
    reused by anything that already holds a session.
    """
    query = await session.get(SearchQuery, query_id)
    if query is None:
        return TaskResult.empty(f"No search query with id {query_id}")

    # The provider follows the query's own source, so a job that asked for
    # Reddit runs its Reddit queries against Reddit rather than against
    # whichever provider happened to be hard-coded here.
    provider = provider_for(query.source_type)
    if provider is None:
        return TaskResult.empty(
            f"No adapter for source {query.source_type.value}; query {query_id} skipped"
        )

    try:
        service = SearchService(session, provider)
        stored, returned, error = await run_query_safely(service, query, job_id=job_id)

        await QueryService(session).record_run(query, result_count=returned, servers_found=0)

        await bump(
            session,
            job_id,
            queries_processed=1,
            search_results=returned,
            errors=1 if error else 0,
        )

        # Each stage queues the next rather than a coordinator driving them, so
        # a stage that fails costs only its own item.
        for row in stored:
            fetch_page.delay(row.id)

        return TaskResult(
            ok=error is None,
            counts={"returned": returned, "stored": len(stored)},
            ids=[row.id for row in stored],
            error=error,
        )
    finally:
        await provider.close()
