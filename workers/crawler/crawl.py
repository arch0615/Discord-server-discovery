"""Fetching public pages found by search (use case UC-14).

Each task is a thin wrapper around a module-level async function. The wrapper
owns the transaction and the JSON boundary; the function owns the logic, which
means it can be exercised without a Celery worker and called directly by
anything already holding a session.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.logging import get_logger
from backend.models.discovery import SearchResult
from backend.models.logs import CrawlerLog
from backend.services.discovery.orchestrator import bump
from sources.crawler import cache as page_cache
from sources.crawler.browser import BrowserRenderer, check_availability, should_render
from sources.crawler.fetcher import FetchOutcome, PageFetcher
from sources.crawler.parser import parse_page
from workers.app import celery_app
from workers.base import TaskResult, with_session
from workers.discord.extract import extract_from_result
from workers.retries import policy

logger = get_logger(__name__)


async def fetch_page_for(session: AsyncSession, result_id: int) -> TaskResult:
    """Fetch one search result's page and mark it processed.

    Idempotent by way of the ``processed`` flag: a result already handled is
    skipped rather than fetched again, so a repeated task costs no request.

    Every outcome — including robots.txt refusing us — is recorded in the
    crawler log rather than raised. A page that cannot be fetched is a fact
    about that page, not a task failure to retry.
    """
    result = await session.get(SearchResult, result_id)
    if result is None:
        return TaskResult.empty(f"No search result with id {result_id}")

    if result.processed:
        return TaskResult(ok=True, counts={"skipped": 1}, ids=[])

    fetcher = PageFetcher()
    try:
        fetched = await fetcher.fetch(result.url)

        # Escalate to a browser only for a page that loaded but carried
        # nothing — the shape of a client-rendered application. Rendering
        # everything would cost an order of magnitude for no gain.
        if fetched.ok and should_render(fetched) and check_availability().available:
            renderer = BrowserRenderer()
            try:
                rendered = await renderer.render(result.url)
                if rendered.ok:
                    fetched = rendered
            finally:
                await renderer.close()

        session.add(
            CrawlerLog(
                job_id=result.job_id,
                source_type=result.source_type,
                url=result.url,
                status="ok" if fetched.ok else fetched.outcome.value,
                response_code=fetched.status_code,
                duration_ms=fetched.duration_ms,
                error=fetched.error,
            )
        )

        result.processed = True

        if not fetched.ok or fetched.html is None:
            return TaskResult(ok=True, counts={"fetched": 0}, ids=[], error=fetched.error)

        page = parse_page(fetched.html, fetched.final_url or result.url)

        # The parsed title and description improve on what search returned, and
        # are what classification later reads.
        if page.title and not result.title:
            result.title = page.title[:500]
        if page.description and not result.snippet:
            result.snippet = page.description

        # Hand the parsed page to the extraction stage rather than making it
        # fetch the same URL again. Best-effort: a miss there falls back to a
        # fetch, so a Redis outage costs a request, not a result.
        await page_cache.store(result.url, page)

        await bump(session, result.job_id, pages_crawled=1)
        await session.flush()

        extract_from_result.delay(result.id)

        return TaskResult(
            ok=True,
            counts={
                "fetched": 1,
                "links": len(page.links),
                "text_chars": len(page.text),
            },
            ids=[result.id],
        )
    finally:
        await fetcher.close()


async def outcome_counts_for(session: AsyncSession, job_id: int) -> TaskResult:
    """Summarise why pages were or were not fetched for a job.

    Exists so a job that produced nothing can be explained. "Zero communities
    found" and "every page was disallowed by robots.txt" look identical in the
    result count and are entirely different problems.
    """
    rows = (
        await session.execute(
            select(CrawlerLog.status, func.count())
            .where(CrawlerLog.job_id == job_id)
            .group_by(CrawlerLog.status)
        )
    ).all()

    known = {outcome.value for outcome in FetchOutcome} | {"ok"}
    counts = {str(status): int(count) for status, count in rows if str(status) in known}
    return TaskResult(ok=True, counts=counts, ids=[])


@celery_app.task(name="workers.crawler.fetch_page", bind=True, **policy())
def fetch_page(self: Any, result_id: int) -> dict[str, Any]:
    """Celery entry point for :func:`fetch_page_for`."""
    del self
    return with_session(lambda session: fetch_page_for(session, result_id)).to_dict()


@celery_app.task(name="workers.crawler.outcome_counts")
def outcome_counts(job_id: int) -> dict[str, Any]:
    """Celery entry point for :func:`outcome_counts_for`."""
    return with_session(lambda session: outcome_counts_for(session, job_id)).to_dict()
