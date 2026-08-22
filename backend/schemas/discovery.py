"""Discovery job schemas (use cases UC-09, UC-40, UC-43)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import Field, computed_field

from backend.core.enums import JobStatus, SourceType
from backend.schemas.common import APIModel

# Caps on a single job, so one launch cannot exhaust a search quota or a crawl
# budget in one go (use case UC-93).
MAX_QUERIES_PER_JOB = 500


class DiscoveryStartRequest(APIModel):
    """Configuration for a manual discovery run (use case UC-09)."""

    occupation_id: int = Field(gt=0)
    country: str | None = Field(default=None, max_length=80)
    language: str | None = Field(default=None, max_length=40)
    sources: list[SourceType] = Field(
        min_length=1, description="Adapters to run; each is isolated from the others"
    )
    max_queries: Annotated[int, Field(ge=1, le=MAX_QUERIES_PER_JOB)] = 100
    min_relevance: Annotated[float, Field(ge=0, le=100)] = 60
    force_refresh: bool = Field(
        default=False,
        description=(
            "Re-run queries executed recently. Off by default so a repeat launch "
            "does not spend quota re-asking the same questions (use case UC-76)."
        ),
    )


class DiscoveryJobRead(APIModel):
    """Job state and pipeline counters (use cases UC-40, UC-41)."""

    id: int
    status: JobStatus
    occupation_id: int | None
    occupation_name: str | None
    country: str | None
    language: str | None
    sources: list[SourceType] = Field(default_factory=list)

    started_at: datetime | None
    completed_at: datetime | None

    # Pipeline counters, in the order the specification's funnel presents them.
    queries_total: int = Field(default=0, ge=0)
    queries_processed: int = Field(default=0, ge=0)
    search_results: int = Field(default=0, ge=0)
    pages_crawled: int = Field(default=0, ge=0)
    invites_found: int = Field(default=0, ge=0)
    unique_servers: int = Field(default=0, ge=0)
    relevant_servers: int = Field(default=0, ge=0)
    duplicates_skipped: int = Field(default=0, ge=0)
    errors: int = Field(default=0, ge=0)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def progress(self) -> float:
        """Completion fraction 0-1, derived from queries processed."""
        if self.queries_total <= 0:
            return 0.0
        return min(1.0, self.queries_processed / self.queries_total)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_terminal(self) -> bool:
        """True once the job will not change again."""
        return self.status in {
            JobStatus.COMPLETED,
            JobStatus.STOPPED,
            JobStatus.FAILED,
        }
