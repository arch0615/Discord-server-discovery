"""Search execution and result persistence."""

from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.core.enums import SourceType
from backend.models.discovery import SearchQuery, SearchResult
from backend.models.occupation import Occupation
from backend.services.discovery.search_service import SearchService, run_query_safely
from sources.search.brave import BraveSearchProvider


def _provider(handler: Any) -> BraveSearchProvider:
    settings = Settings(
        brave_search_api_key="k",
        search_requests_per_minute=6000,
        search_daily_request_limit=0,
    )
    return BraveSearchProvider(
        settings=settings,
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


def _ok(count: int, start: int = 0) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "web": {
                "results": [
                    {
                        "title": f"Result {index}",
                        "url": f"https://example.test/{index}",
                        "description": f"Snippet {index}",
                    }
                    for index in range(start, start + count)
                ]
            }
        },
    )


async def _query(session: AsyncSession, text: str = '"warehouse" discord') -> SearchQuery:
    occupation = Occupation(name=f"Occ {text}", category="Logistics")
    session.add(occupation)
    await session.flush()
    query = SearchQuery(
        occupation_id=occupation.id,
        query=text,
        query_normalised=text.lower(),
        source_type=SourceType.SEARCH_ENGINE,
    )
    session.add(query)
    await session.flush()
    return query


async def test_results_are_persisted_with_their_context(
    db_session: AsyncSession,
) -> None:
    query = await _query(db_session)
    service = SearchService(db_session, _provider(lambda request: _ok(3)))

    stored, returned = await service.run_query(query, job_id=None, limit=3)

    assert returned == 3
    assert len(stored) == 3
    assert stored[0].query_id == query.id
    assert stored[0].source_type is SourceType.SEARCH_ENGINE
    assert stored[0].rank == 1
    # The provider's payload is kept for later re-analysis.
    assert stored[0].raw_data is not None


async def test_the_same_url_is_stored_once_per_job(db_session: AsyncSession) -> None:
    """The same page legitimately appears in several queries' results."""
    from backend.models.discovery import DiscoveryJob

    job = DiscoveryJob()
    db_session.add(job)
    await db_session.flush()

    first = await _query(db_session, "query one")
    second = await _query(db_session, "query two")
    service = SearchService(db_session, _provider(lambda request: _ok(3)))

    await service.run_query(first, job_id=job.id, limit=3)
    stored, returned = await service.run_query(second, job_id=job.id, limit=3)

    # The provider still returned three; none were new to this job.
    assert returned == 3
    assert stored == []

    total = (
        await db_session.execute(
            select(func.count()).select_from(SearchResult).where(SearchResult.job_id == job.id)
        )
    ).scalar_one()
    assert total == 3


async def test_duplicate_urls_within_one_response_are_collapsed(
    db_session: AsyncSession,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "web": {
                    "results": [
                        {"title": "A", "url": "https://example.test/same"},
                        {"title": "B", "url": "https://example.test/same"},
                    ]
                }
            },
        )

    query = await _query(db_session)
    service = SearchService(db_session, _provider(handler))

    stored, _ = await service.run_query(query, limit=2)

    assert len(stored) == 1


async def test_a_source_failure_is_reported_rather_than_raised(
    db_session: AsyncSession,
) -> None:
    """One failing source must not end a discovery job (use case UC-42)."""
    query = await _query(db_session)
    service = SearchService(db_session, _provider(lambda request: httpx.Response(503)))

    stored, returned, error = await run_query_safely(service, query)

    assert stored == []
    assert returned == 0
    assert error is not None
    assert "ProviderUnavailable" in error


async def test_an_unconfigured_source_is_skipped_without_an_error(
    db_session: AsyncSession,
) -> None:
    """Never set up is not the same as broken."""
    query = await _query(db_session)
    provider = BraveSearchProvider(settings=Settings(brave_search_api_key=""))
    service = SearchService(db_session, provider)

    stored, returned, error = await run_query_safely(service, query)

    assert stored == []
    assert returned == 0
    assert error is None


async def test_an_empty_result_set_stores_nothing_and_is_not_an_error(
    db_session: AsyncSession,
) -> None:
    query = await _query(db_session)
    service = SearchService(db_session, _provider(lambda request: _ok(0)))

    stored, returned, error = await run_query_safely(service, query)

    assert stored == []
    assert returned == 0
    assert error is None
