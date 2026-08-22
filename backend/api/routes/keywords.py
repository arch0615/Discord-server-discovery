"""Keyword endpoints (use cases UC-06, UC-07)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, status

from backend.api.deps import DbSession, RequireAdmin, RequireResearcher
from backend.core.enums import KeywordType
from backend.schemas.common import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    Page,
)
from backend.schemas.keyword import (
    KeywordBulkCreate,
    KeywordBulkResult,
    KeywordCreate,
    KeywordRead,
    KeywordUpdate,
)
from backend.services.keyword import KeywordService

router = APIRouter(prefix="/keywords", tags=["keywords"])


@router.get("", response_model=Page[KeywordRead], summary="List keywords")
async def list_keywords(
    session: DbSession,
    _user: RequireResearcher,
    occupation_id: int | None = Query(default=None, gt=0),
    keyword_type: KeywordType | None = None,
    search: str | None = Query(default=None, max_length=160),
    active_only: bool = False,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
) -> Page[KeywordRead]:
    """Filtered, paginated keyword list.

    Paginated because a mature installation carries thousands of keywords
    across all occupations.
    """
    items, total = await KeywordService(session).list_page(
        page=page,
        page_size=page_size,
        occupation_id=occupation_id,
        keyword_type=keyword_type,
        search=search,
        active_only=active_only,
    )
    return Page[KeywordRead].build(items=items, total=total, page=page, page_size=page_size)


@router.post(
    "",
    response_model=KeywordRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a keyword",
    responses={
        404: {"description": "No such occupation"},
        409: {"description": "That keyword already exists for this occupation"},
    },
)
async def create_keyword(
    payload: KeywordCreate, session: DbSession, _user: RequireAdmin
) -> KeywordRead:
    keyword = await KeywordService(session).create(payload)
    await session.commit()
    return keyword


@router.post(
    "/bulk",
    response_model=KeywordBulkResult,
    status_code=status.HTTP_201_CREATED,
    summary="Add many keywords",
    responses={404: {"description": "No such occupation"}},
)
async def bulk_create_keywords(
    payload: KeywordBulkCreate, session: DbSession, _user: RequireAdmin
) -> KeywordBulkResult:
    """Paste a list of keywords (use case UC-07).

    Duplicates — within the payload and against what is stored — are skipped and
    counted rather than failing the request, so pasting a list that overlaps an
    existing one succeeds and reports how much was new.
    """
    result = await KeywordService(session).bulk_create(payload)
    await session.commit()
    return result


@router.patch(
    "/{keyword_id}",
    response_model=KeywordRead,
    summary="Update a keyword",
    responses={
        404: {"description": "No such keyword"},
        409: {"description": "That keyword already exists for this occupation"},
    },
)
async def update_keyword(
    keyword_id: int, payload: KeywordUpdate, session: DbSession, _user: RequireAdmin
) -> KeywordRead:
    keyword = await KeywordService(session).update(keyword_id, payload)
    await session.commit()
    return keyword


@router.delete(
    "/{keyword_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a keyword",
    responses={404: {"description": "No such keyword"}},
)
async def delete_keyword(keyword_id: int, session: DbSession, _user: RequireAdmin) -> None:
    await KeywordService(session).delete(keyword_id)
    await session.commit()
