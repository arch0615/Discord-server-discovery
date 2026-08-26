"""Discovery job schemas (use cases UC-09, UC-40, UC-43)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from pydantic import Field, computed_field, field_validator, model_validator

from backend.core.enums import JobStatus, SourceType
from backend.schemas.common import APIModel

# Caps on a single job, so one launch cannot exhaust a search quota or a crawl
# budget in one go (use case UC-93).
MAX_QUERIES_PER_JOB = 500


#: Occupations one launch may cover. A run per occupation is a real cost in
#: search quota, and a form that lets someone tick forty of them by accident is
#: not doing them a favour.
MAX_OCCUPATIONS_PER_LAUNCH = 13


class DiscoveryStartRequest(APIModel):
    """Configuration for a manual discovery run (use case UC-09).

    One launch may name several occupations, and produces one run for each.
    That is not an implementation shortcut: a job is scoped to an occupation
    throughout — classification scores a community against one, the dashboard
    breaks results down by one, and the counters only mean something when they
    describe one. A single job spanning several would report totals nobody
    could attribute, and could not be stopped for one occupation but not
    another.
    """

    occupation_ids: list[int] = Field(
        min_length=1,
        max_length=MAX_OCCUPATIONS_PER_LAUNCH,
        description="One run is created per occupation, sharing the query budget",
    )
    country: str | None = Field(default=None, max_length=80)
    language: str | None = Field(default=None, max_length=40)
    sources: list[SourceType] = Field(
        min_length=1, description="Adapters to run; each is isolated from the others"
    )
    #: The budget for the whole launch, divided between the occupations named
    #: above — not a budget per occupation. Ticking five must not quietly cost
    #: five times as much.
    max_queries: Annotated[int, Field(ge=1, le=MAX_QUERIES_PER_JOB)] = 100
    min_relevance: Annotated[float, Field(ge=0, le=100)] = 60
    force_refresh: bool = Field(
        default=False,
        description=(
            "Re-run queries executed recently. Off by default so a repeat launch "
            "does not spend quota re-asking the same questions (use case UC-76)."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _accept_a_single_occupation(cls, data: Any) -> Any:
        """Take `occupation_id` as a one-element `occupation_ids`.

        The field was singular before a launch could cover several. Accepting
        the old name keeps any existing caller working rather than failing it
        on a rename that gains it nothing.
        """
        if not isinstance(data, dict):
            return data
        if "occupation_ids" not in data and "occupation_id" in data:
            data = {**data, "occupation_ids": [data["occupation_id"]]}
            data.pop("occupation_id", None)
        return data

    @field_validator("occupation_ids")
    @classmethod
    def _reject_repeats(cls, value: list[int]) -> list[int]:
        """The same occupation twice would start two identical runs.

        Order is kept: the budget is split in the order given, and the earliest
        take the remainder, so a stable order makes the split predictable.
        """
        seen: dict[int, None] = {}
        for identifier in value:
            if identifier <= 0:
                raise ValueError("An occupation id must be positive.")
            seen.setdefault(identifier, None)
        return list(seen)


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
