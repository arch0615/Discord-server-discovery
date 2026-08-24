"""Export endpoints (use cases UC-34 to UC-37)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from backend.api.deps import DbSession, RequireResearcher
from backend.core.enums import InviteStatus, ReviewStatus, SourceType
from backend.schemas.export import EXPORT_COLUMNS, ExportFormat
from backend.schemas.server import ServerFilters
from backend.services.export import MAX_EXPORT_ROWS, ExportService

router = APIRouter(prefix="/exports", tags=["exports"])

MEDIA_TYPES = {
    ExportFormat.CSV: "text/csv; charset=utf-8",
    ExportFormat.JSON: "application/json",
}


@router.get(
    "/columns",
    summary="Columns an export contains",
)
async def export_columns(_user: RequireResearcher) -> dict[str, object]:
    """What an export will contain, so the UI can say so before generating it."""
    return {"columns": list(EXPORT_COLUMNS), "max_rows": MAX_EXPORT_ROWS}


@router.get(
    "/servers",
    summary="Export communities as CSV or JSON",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"text/csv": {}, "application/json": {}}},
        409: {"description": "The export is empty or larger than the row limit"},
        422: {"description": "The selection is empty or too large"},
    },
)
async def export_servers(
    session: DbSession,
    _user: RequireResearcher,
    fmt: Annotated[ExportFormat, Query(alias="format")] = ExportFormat.CSV,
    ids: Annotated[
        list[int] | None,
        Query(description="Export exactly these communities; omit to export a filter"),
    ] = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
    occupation: Annotated[str | None, Query(max_length=120)] = None,
    country: Annotated[str | None, Query(max_length=80)] = None,
    language: Annotated[str | None, Query(max_length=40)] = None,
    invite_status: InviteStatus | None = None,
    review_status: ReviewStatus | None = None,
    source: SourceType | None = None,
    min_relevance: Annotated[float | None, Query(ge=0, le=100)] = None,
    min_members: Annotated[int | None, Query(ge=0)] = None,
    discovered_after: datetime | None = None,
    sort: Annotated[str, Query(max_length=40)] = "relevance_score",
    order: Annotated[str, Query(pattern="^(asc|desc)$")] = "desc",
) -> StreamingResponse:
    """Download the current selection or the current filter.

    The filter parameters are the server list's, unchanged: an export should be
    exactly what the operator is looking at, and a second filter vocabulary
    would eventually disagree with the first (use cases UC-36, UC-37).

    The row count is established before any bytes are sent, so a too-large
    export is refused with a readable response rather than failing part-way
    through a download the browser has already begun writing to disk.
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

    service = ExportService(session)
    statement, total = await service.plan(filters, ids)

    body = (
        service.csv_bytes(statement)
        if fmt is ExportFormat.CSV
        else service.json_bytes(statement, total=total)
    )

    return StreamingResponse(
        body,
        media_type=MEDIA_TYPES[fmt],
        headers={
            "Content-Disposition": f'attachment; filename="{service.filename(fmt)}"',
            # The count is a header rather than only a row in the file, so a
            # client can check completeness without parsing the download.
            "X-Export-Rows": str(total),
            # An export is a point-in-time extract; a cached one would quietly
            # serve yesterday's findings.
            "Cache-Control": "no-store",
        },
    )
