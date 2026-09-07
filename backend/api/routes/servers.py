"""Discovered community endpoints (use cases UC-25 to UC-39)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, status
from pydantic import Field, model_validator

from backend.api.deps import CurrentUser, DbSession, RequireResearcher
from backend.core.enums import InviteStatus, JoinStatus, ReviewStatus, SourceType
from backend.schemas.common import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    APIModel,
    MessageResponse,
    Page,
)
from backend.schemas.server import (
    DiscordServerDetailRead,
    DiscordServerRead,
    ServerFilters,
)
from backend.services.server import ServerService

router = APIRouter(prefix="/servers", tags=["servers"])

#: Cap on a bulk review, so one request cannot rewrite the whole table.
MAX_BULK_REVIEW = 500


class ServerUpdateRequest(APIModel):
    """Operator edits to a community.

    Two things are editable, and they are separate on purpose. The review
    verdict says whether the community belongs in the research; it is stored as
    history and leaves the classifier's own output intact so a disagreement
    stays visible (use case UC-79). The join status says what the operator has
    done about it. Discovered metadata and scores are never editable — they
    come from the pipeline.

    Both are optional so either can be set alone. A request naming neither
    changes nothing and says so.
    """

    review_status: ReviewStatus | None = None
    join_status: JoinStatus | None = None
    note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _something_to_do(self) -> ServerUpdateRequest:
        if self.review_status is None and self.join_status is None:
            raise ValueError("Name a review_status, a join_status, or both.")
        return self


class BulkReviewRequest(APIModel):
    """Apply one verdict to several communities (use case UC-87)."""

    server_ids: list[int] = Field(min_length=1, max_length=MAX_BULK_REVIEW)
    review_status: ReviewStatus


@router.get("", response_model=Page[DiscordServerRead], summary="List servers")
async def list_servers(
    session: DbSession,
    _user: RequireResearcher,
    search: str | None = Query(default=None, max_length=200),
    occupation: str | None = Query(default=None, max_length=120),
    country: str | None = Query(default=None, max_length=80),
    language: str | None = Query(default=None, max_length=40),
    invite_status: InviteStatus | None = None,
    review_status: ReviewStatus | None = None,
    source: SourceType | None = None,
    min_relevance: Annotated[float | None, Query(ge=0, le=100)] = None,
    min_members: Annotated[int | None, Query(ge=0)] = None,
    discovered_after: datetime | None = None,
    sort: str = Query(default="relevance_score", max_length=40),
    order: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
) -> Page[DiscordServerRead]:
    """Filtered, sorted, paginated communities (use cases UC-25 to UC-32).

    ``min_relevance`` filters what is returned, never what is stored. Every
    discovered community is kept regardless of score so the whole history can be
    re-scored when the formula changes (docs/CONVENTIONS.md section 7).

    ``min_members`` excludes communities whose member count is not publicly
    available rather than treating them as zero (use case UC-31).
    """
    filters = ServerFilters(
        search=search,
        occupation=occupation,
        country=country,
        language=language,
        invite_status=invite_status,
        review_status=review_status,
        source=source,
        min_relevance=min_relevance,
        min_members=min_members,
        discovered_after=discovered_after,
        sort=sort,
        order=order,
    )

    items, total = await ServerService(session).search(filters, page=page, page_size=page_size)
    return Page[DiscordServerRead].build(
        items=items, total=total, page=page, page_size=page_size
    )


@router.get(
    "/{server_id}",
    response_model=DiscordServerDetailRead,
    summary="Get a server",
    responses={404: {"description": "No such server"}},
)
async def get_server(
    server_id: int, session: DbSession, _user: RequireResearcher
) -> DiscordServerDetailRead:
    """One community with its invites, sources, and classification reason."""
    return await ServerService(session).detail(server_id)


@router.patch(
    "/{server_id}",
    response_model=DiscordServerDetailRead,
    summary="Review a server or record what was done about it",
    responses={404: {"description": "No such server"}},
)
async def review_server(
    server_id: int,
    payload: ServerUpdateRequest,
    session: DbSession,
    user: CurrentUser,
) -> DiscordServerDetailRead:
    """Record an operator's verdict, what they did about it, or both.

    A verdict is appended as history rather than replacing the last one, so a
    change of mind is auditable, and marking a community blocked also adds it
    to the blocklist so the block survives rediscovery. The join status carries
    none of that: it is a working marker flipped from the table, and its
    previous value is not something anyone needs to audit
    (use cases UC-37 to UC-39).
    """
    service = ServerService(session)
    if payload.review_status is not None:
        await service.review(
            server_id, payload.review_status, user_id=user.id, note=payload.note
        )
    if payload.join_status is not None:
        await service.set_join_status(server_id, payload.join_status)
    await session.commit()
    return await service.detail(server_id)


@router.post(
    "/bulk-review",
    response_model=MessageResponse,
    summary="Review several servers",
)
async def bulk_review(
    payload: BulkReviewRequest, session: DbSession, user: CurrentUser
) -> MessageResponse:
    """Apply one verdict to several communities at once (use case UC-87)."""
    reviewed = await ServerService(session).review_many(
        payload.server_ids, payload.review_status, user_id=user.id
    )
    await session.commit()
    return MessageResponse(
        message=f"Marked {reviewed} server{'' if reviewed == 1 else 's'} "
        f"as {payload.review_status.value}."
    )


@router.post(
    "/{server_id}/revalidate",
    response_model=MessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Revalidate a server's invites",
    responses={404: {"description": "No such server"}},
)
async def revalidate_server(
    server_id: int, session: DbSession, _user: RequireResearcher
) -> MessageResponse:
    """Queue an immediate recheck of this community's invites (use case UC-35).

    Returns as soon as the work is queued rather than waiting for Discord. A
    validation can take seconds or be deferred by a rate limit, and holding an
    HTTP request open for either would be worse than reporting progress in the
    interface.
    """
    service = ServerService(session)
    server = await service.get(server_id)

    from workers.discord.validate import validate_invite

    for invite in server.invites:
        validate_invite.delay(invite.id)

    queued = len(server.invites)
    return MessageResponse(
        message=(
            f"Queued {queued} invite{'' if queued == 1 else 's'} for revalidation."
            if queued
            else "This community has no invites to revalidate."
        )
    )
