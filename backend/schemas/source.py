"""Discovery source catalogue and health shapes (use cases UC-47, UC-60)."""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import Field

from backend.core.enums import SourceStatus, SourceType
from backend.schemas.common import APIModel


class SourceRead(APIModel):
    """One source and whether a job can select it."""

    source_type: SourceType
    #: The adapter's own name, which is what appears in logs.
    name: str
    description: str
    searchable: bool = Field(description="Whether this source can answer a query at all")
    configured: bool = Field(description="Whether its credentials are present")
    available: bool = Field(description="Whether a discovery job can select it now")
    reason: str | None = Field(default=None, description="Why it is unavailable, when it is")


class SourceHealthRead(APIModel):
    """One adapter's current operational state."""

    name: str
    source_type: SourceType
    status: SourceStatus
    detail: str | None = None
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
