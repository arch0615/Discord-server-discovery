"""Discord server and invite schemas.

Two field-level rules carry real meaning here and are enforced by the types:

* ``member_count`` and ``online_count`` are nullable. Null means "not publicly
  available", never zero — a filter or aggregate that conflates the two silently
  drops valid communities (use case UC-31).
* Relevance is stored as three inputs plus one derived score, so the final score
  can be recomputed for the whole history when the formula changes
  (docs/CONVENTIONS.md section 7).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import Field, computed_field

from backend.core.enums import (
    InviteStatus,
    JoinStatus,
    RelevanceBand,
    ReviewStatus,
    SourceType,
    relevance_band,
)
from backend.schemas.common import APIModel

Score = Annotated[float, Field(ge=0, le=100)]
Confidence = Annotated[float, Field(ge=0, le=1)]


class DiscordInviteRead(APIModel):
    """One public invite. A server may have several (use case UC-63)."""

    id: int
    invite_code: str
    invite_url: str
    status: InviteStatus
    first_seen_at: datetime
    last_checked_at: datetime | None


class ServerSourceRead(APIModel):
    """Where a community was found. Preserved per source (use case UC-20)."""

    id: int
    source_type: SourceType
    source_url: str
    source_title: str | None
    discovered_at: datetime


class DiscordServerRead(APIModel):
    """A discovered community, as shown in the server table."""

    id: int
    guild_id: str | None = Field(
        default=None,
        description="Discord snowflake, available once an invite resolves",
    )
    name: str
    description: str | None
    icon_url: str | None

    member_count: int | None = Field(
        default=None, ge=0, description="Null means not publicly available, not zero"
    )
    online_count: int | None = Field(default=None, ge=0)

    language: str | None
    language_confidence: Confidence | None
    country: str | None
    country_confidence: Confidence | None

    # --- Relevance: three stored inputs, one derived score ---
    keyword_score: Score = Field(description="Deterministic pre-AI score, always set")
    ai_relevance_score: Score | None = Field(
        default=None, description="Null when the AI stage was skipped"
    )
    ai_confidence: Confidence | None = Field(
        default=None, description="Null when the AI stage was skipped"
    )
    relevance_score: Score = Field(description="Derived final score used for ranking")

    review_status: ReviewStatus = ReviewStatus.UNREVIEWED
    join_status: JoinStatus = Field(
        default=JoinStatus.NONE,
        description="What the operator has done about this community",
    )
    invite_status: InviteStatus = InviteStatus.UNKNOWN
    primary_invite_url: str | None
    occupations: list[str] = Field(
        default_factory=list,
        description="Occupations this community was judged relevant to",
    )
    occupations_assigned_by: str | None = Field(
        default=None,
        description=(
            "What decided the occupations above — 'human', 'ai' or 'keyword'. "
            "The strongest basis among them, so the UI can avoid presenting a "
            "keyword match as something a model vouched for"
        ),
    )
    found_for: list[str] = Field(
        default_factory=list,
        description=(
            "Occupations whose searches turned this community up. Provenance, "
            "not a judgement: every discovered community has at least one, and "
            "it says where the row came from rather than what it is about"
        ),
    )
    industry: str | None
    primary_source: str | None

    first_discovered_at: datetime
    last_seen_at: datetime
    last_validated_at: datetime | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def relevance_band(self) -> RelevanceBand:
        """Named band for the final score, so the UI never re-derives it."""
        return relevance_band(self.relevance_score)


class DiscordServerDetailRead(DiscordServerRead):
    """Server detail view (use case UC-33)."""

    invites: list[DiscordInviteRead] = Field(default_factory=list)
    sources: list[ServerSourceRead] = Field(default_factory=list)
    classification_reason: str | None = Field(
        default=None, description="The classifier's stated reason for its verdict"
    )


class DiscordServerUpdate(APIModel):
    """Operator edits to a server.

    Only the manual review verdict is editable. Discovered metadata and scores
    are produced by the pipeline; a human overrides them by review, which is
    stored separately and never erases classification history (use case UC-79).
    """

    review_status: ReviewStatus | None = None


class ServerFilters(APIModel):
    """Query parameters accepted by the server list endpoint.

    ``min_relevance`` filters what is *returned*, never what is stored. Every
    discovered server is persisted regardless of score so the whole history can
    be re-scored when the formula changes (docs/CONVENTIONS.md section 7).
    """

    search: str | None = Field(default=None, max_length=200)
    occupation: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, max_length=80)
    language: str | None = Field(default=None, max_length=40)
    invite_status: InviteStatus | None = None
    review_status: ReviewStatus | None = None
    source: SourceType | None = None
    min_relevance: Score | None = None
    min_members: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Servers with no public member count are excluded when this is set, "
            "rather than treated as zero"
        ),
    )
    discovered_after: datetime | None = None
    sort: str = Field(default="relevance_score", max_length=40)
    order: str = Field(default="desc", pattern="^(asc|desc)$")
