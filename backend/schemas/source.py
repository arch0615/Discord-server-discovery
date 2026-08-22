"""Discovery source health schemas (use cases UC-47, UC-48, UC-60)."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from backend.core.enums import SourceStatus, SourceType
from backend.schemas.common import APIModel


class SourceHealthRead(APIModel):
    """Operational state of one external source.

    Effectiveness is measured by relevant servers produced, not by raw link
    count: a source yielding many Discord links but few relevant communities
    ranks below one yielding fewer, better matches (use case UC-47).
    """

    id: int
    name: str
    source_type: SourceType
    status: SourceStatus
    enabled: bool = True

    requests_today: int = Field(default=0, ge=0)
    servers_found: int = Field(default=0, ge=0)
    relevant_servers: int = Field(default=0, ge=0)
    success_rate: float | None = Field(
        default=None, ge=0, le=1, description="Null until requests have been made"
    )

    last_request_at: datetime | None = None
    retry_after: datetime | None = Field(
        default=None, description="Set while the source is rate limited"
    )
    last_error: str | None = None
