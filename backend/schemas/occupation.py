"""Occupation schemas (use cases UC-03 to UC-05)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import Field

from backend.schemas.common import APIModel

OccupationName = Annotated[str, Field(min_length=1, max_length=120)]
CategoryName = Annotated[str, Field(min_length=1, max_length=80)]


class OccupationCreate(APIModel):
    """Payload for creating an occupation."""

    name: OccupationName
    category: CategoryName
    description: str | None = Field(default=None, max_length=1000)
    active: bool = True


class OccupationUpdate(APIModel):
    """Patch payload. Omitted fields are left unchanged.

    Deactivating rather than deleting preserves servers, searches, keywords, and
    metrics already attached to the occupation (use case UC-05).
    """

    name: OccupationName | None = None
    category: CategoryName | None = None
    description: str | None = Field(default=None, max_length=1000)
    active: bool | None = None


class OccupationRead(APIModel):
    """Occupation as returned by the API."""

    id: int
    name: str
    category: str
    description: str | None
    active: bool

    # Aggregates for the occupations table (design architecture.txt section 30).
    keyword_count: int = Field(default=0, ge=0)
    server_count: int = Field(default=0, ge=0)
    average_relevance: float | None = Field(
        default=None,
        ge=0,
        le=100,
        description="Mean relevance of matched servers; null when none matched",
    )

    created_at: datetime
