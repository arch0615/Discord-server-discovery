"""Search query endpoints (use cases UC-45, UC-46)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from backend.api.deps import DbSession, RequireResearcher
from backend.core.enums import SourceType
from backend.repositories.query import SearchQueryRepository
from backend.schemas.common import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, Page
from backend.schemas.query import (
    QueryPreview,
    QueryPreviewResponse,
    SearchQueryRead,
)
from backend.services.discovery.query_service import QueryService

router = APIRouter(prefix="/queries", tags=["queries"])

#: A preview is for eyeballing the shape of what would run, not for dumping the
#: whole set into a browser.
MAX_PREVIEW = 200


@router.get("", response_model=Page[SearchQueryRead], summary="List search queries")
async def list_queries(
    session: DbSession,
    _user: RequireResearcher,
    occupation_id: int | None = Query(default=None, gt=0),
    source_type: SourceType | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
) -> Page[SearchQueryRead]:
    """Stored queries ordered by measured effectiveness."""
    repo = SearchQueryRepository(session)
    statement = repo.base_query()

    if occupation_id is not None:
        statement = statement.where(repo.model.occupation_id == occupation_id)
    if source_type is not None:
        statement = statement.where(repo.model.source_type == source_type)

    rows, total = await repo.paginate(statement, page=page, page_size=page_size)
    return Page[SearchQueryRead].build(
        items=[SearchQueryRead.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/preview",
    response_model=QueryPreviewResponse,
    summary="Preview generated queries",
    responses={404: {"description": "No such occupation"}},
)
async def preview_queries(
    session: DbSession,
    _user: RequireResearcher,
    occupation_id: Annotated[int, Query(gt=0)],
    country: str | None = Query(default=None, max_length=80),
    language: str | None = Query(default=None, max_length=40),
    limit: Annotated[int, Query(ge=1, le=MAX_PREVIEW)] = 50,
) -> QueryPreviewResponse:
    """Show what a discovery job would search for, without storing or running it.

    Lets an operator see the effect of a keyword change before spending any
    search quota on it.
    """
    service = QueryService(session)
    generated = await service.generate_for_occupation(
        occupation_id, country=country, language=language
    )

    return QueryPreviewResponse(
        occupation_id=occupation_id,
        total_generated=len(generated),
        queries=[
            QueryPreview(
                query=entry.query,
                priority=entry.priority,
                template_label=entry.template_label,
            )
            for entry in generated[:limit]
        ],
    )
