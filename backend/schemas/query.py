"""Search query schemas (use cases UC-45, UC-46)."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field, computed_field

from backend.core.enums import SourceType
from backend.schemas.common import APIModel


class SearchQueryRead(APIModel):
    """A stored query and its measured performance."""

    id: int
    occupation_id: int | None
    query: str
    source_type: SourceType
    country: str | None
    language: str | None
    priority: int = Field(ge=1, le=10)
    active: bool

    run_count: int = Field(ge=0)
    result_count: int = Field(ge=0)
    servers_found: int = Field(ge=0)
    relevant_servers: int = Field(ge=0)
    last_run_at: datetime | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def performance(self) -> float | None:
        """Relevant servers per hundred results, or null before the first run.

        Effectiveness is measured by *relevant* communities, not raw result
        count: a query returning a thousand pages and one useful community is
        worse than one returning forty pages and seven (use case UC-46). Null
        before a run, so "never executed" stays distinct from "scored zero".
        """
        if self.run_count == 0 or self.result_count == 0:
            return None
        return round(self.relevant_servers / self.result_count * 100, 2)


class QueryPreview(APIModel):
    """A generated query that has not been stored yet."""

    query: str
    priority: int = Field(ge=1, le=100)
    template_label: str


class QueryPreviewResponse(APIModel):
    """Result of a dry-run generation."""

    occupation_id: int
    total_generated: int
    queries: list[QueryPreview]
