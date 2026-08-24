"""Dashboard endpoints (use cases UC-02 to UC-07)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from backend.api.deps import DbSession, RequireResearcher
from backend.schemas.dashboard import CategoryCount, DashboardStats, TimeSeriesPoint
from backend.services.dashboard import DashboardService

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

#: The longest window the activity chart will compute. A year of daily points
#: is already more than a chart can render legibly, and the query behind it
#: scans that much of the table.
MAX_ACTIVITY_DAYS = 365


@router.get("/stats", response_model=DashboardStats, summary="Headline counters")
async def stats(session: DbSession, _user: RequireResearcher) -> DashboardStats:
    """The numbers across the top of the overview (use case UC-02)."""
    return await DashboardService(session).stats()


@router.get(
    "/activity",
    response_model=list[TimeSeriesPoint],
    summary="Communities discovered per day",
)
async def activity(
    session: DbSession,
    _user: RequireResearcher,
    days: Annotated[int, Query(ge=1, le=MAX_ACTIVITY_DAYS)] = 30,
) -> list[TimeSeriesPoint]:
    """Daily discovery counts, with quiet days as zero (use case UC-03)."""
    return await DashboardService(session).activity(days)


@router.get(
    "/by-occupation",
    response_model=list[CategoryCount],
    summary="Communities per occupation",
)
async def by_occupation(session: DbSession, _user: RequireResearcher) -> list[CategoryCount]:
    """Which occupations the corpus actually covers (use case UC-04)."""
    return await DashboardService(session).by_occupation()


@router.get(
    "/by-source",
    response_model=list[CategoryCount],
    summary="Communities per source",
)
async def by_source(session: DbSession, _user: RequireResearcher) -> list[CategoryCount]:
    """Which sources are earning their budget (use case UC-05)."""
    return await DashboardService(session).by_source()


@router.get(
    "/by-country",
    response_model=list[CategoryCount],
    summary="Communities per country",
)
async def by_country(session: DbSession, _user: RequireResearcher) -> list[CategoryCount]:
    """Geographic spread, for the communities where it could be inferred."""
    return await DashboardService(session).by_country()


@router.get(
    "/relevance-distribution",
    response_model=list[CategoryCount],
    summary="Communities per relevance band",
)
async def relevance_distribution(
    session: DbSession, _user: RequireResearcher
) -> list[CategoryCount]:
    """How the corpus is scored (use case UC-07).

    Every band is returned, including empty ones: an absent column would read
    as a rendering fault rather than as the finding it is.
    """
    return await DashboardService(session).relevance_distribution()
