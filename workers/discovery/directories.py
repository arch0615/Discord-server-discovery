"""Browsing public Discord directories (use case UC-14).

A directory is a source that is read rather than asked. There is no query to
run, so this stage does not go through the search worker: it collects community
page links from a directory's listings and hands them to the crawl stage, which
already knows how to read a page and pull an invite out of it.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.logging import get_logger
from backend.models.occupation import Occupation
from backend.repositories.keyword import KeywordRepository
from backend.services.discovery.orchestrator import bump
from backend.services.discovery.search_service import SearchService
from sources.directory.base import DirectoryBlocked
from sources.errors import ProviderError
from sources.registry import directory_for, directory_names
from workers.app import celery_app
from workers.base import TaskResult, with_session
from workers.crawler.crawl import fetch_page
from workers.retries import policy

logger = get_logger(__name__)


async def browse_directory_for(
    session: AsyncSession,
    directory: str,
    occupation_id: int,
    job_id: int | None = None,
    limit: int | None = None,
) -> TaskResult:
    """Read one directory's listings and queue what it links to.

    A directory that refuses us — by robots.txt, by a content signal, or with a
    challenge — is recorded and skipped. One source being unreadable must never
    fail a discovery job (use case UC-42), and a challenge is a decision by the
    site that this project treats as final.
    """
    adapter = directory_for(directory)
    if adapter is None:
        return TaskResult.empty(f"No directory adapter named {directory!r}")

    occupation = await session.get(Occupation, occupation_id)
    if occupation is None:
        return TaskResult.empty(f"No occupation with id {occupation_id}")

    keywords = await KeywordRepository(session).for_occupation(occupation_id, active_only=True)
    terms = [occupation.name, *(keyword.keyword for keyword in keywords)]

    try:
        items = await adapter.browse(
            tags=adapter.tags_for(terms),
            limit=limit or adapter.settings.directory_max_results,
        )
    except DirectoryBlocked as error:
        # Deliberately reported as a successful task with zero results: the
        # directory declining to be read is an answer, not a fault to retry.
        logger.warning(
            "Directory declined to be read",
            extra={"directory": directory, "job_id": job_id, "reason": str(error)},
        )
        await bump(session, job_id, errors=1)
        return TaskResult(ok=True, counts={"found": 0}, ids=[], error=str(error))
    except ProviderError as error:
        logger.warning(
            "Directory browse failed",
            extra={"directory": directory, "job_id": job_id, "error": str(error)},
        )
        await bump(session, job_id, errors=1)
        return TaskResult(ok=False, counts={"found": 0}, ids=[], error=str(error))
    finally:
        await adapter.close()

    # No provider: nothing was queried, so there is none to pass.
    stored = await SearchService(session).store_results(items, query=None, job_id=job_id)
    await bump(session, job_id, search_results=len(items))
    await session.flush()

    for row in stored:
        fetch_page.delay(row.id)

    logger.info(
        "Browsed a directory",
        extra={
            "directory": directory,
            "job_id": job_id,
            "found": len(items),
            "stored": len(stored),
        },
    )
    return TaskResult(
        ok=True,
        counts={"found": len(items), "stored": len(stored)},
        ids=[row.id for row in stored],
    )


async def browse_all_directories_for(
    session: AsyncSession, occupation_id: int, job_id: int | None = None
) -> TaskResult:
    """Queue every directory for one job.

    Each directory is its own task so one being slow, blocked, or broken does
    not hold up the others. Nothing is written here, so the session goes
    unused — it is in the signature because every stage takes one, and a
    fan-out stage that quietly differed would be the surprising one.
    """
    del session
    names = directory_names()
    for name in names:
        browse_directory.delay(name, occupation_id, job_id)

    return TaskResult(ok=True, counts={"queued": len(names)}, ids=[])


@celery_app.task(
    name="workers.discovery.browse_directory",
    bind=True,
    # A directory that declined is recorded rather than raised, so a retry
    # here only ever covers a genuine outage.
    **policy(max_retries=1),
)
def browse_directory(
    self: Any,
    directory: str,
    occupation_id: int,
    job_id: int | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    """Celery entry point for :func:`browse_directory_for`."""
    del self
    return with_session(
        lambda session: browse_directory_for(session, directory, occupation_id, job_id, limit)
    ).to_dict()


@celery_app.task(name="workers.discovery.browse_all_directories")
def browse_all_directories(occupation_id: int, job_id: int | None = None) -> dict[str, Any]:
    """Celery entry point for :func:`browse_all_directories_for`."""
    return with_session(
        lambda session: browse_all_directories_for(session, occupation_id, job_id)
    ).to_dict()
