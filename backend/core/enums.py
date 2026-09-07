"""Domain vocabularies.

Shared by the Pydantic schemas and, from the database phase onward, by the
SQLAlchemy models — so a status string has exactly one definition across the
stack. The string values are the wire format and must stay in step with
``frontend/lib/domain.ts``.
"""

from __future__ import annotations

from enum import StrEnum


class InviteStatus(StrEnum):
    """Lifecycle of a single public Discord invite (use case UC-17)."""

    VALID = "valid"
    INVALID = "invalid"
    EXPIRED = "expired"
    UNKNOWN = "unknown"
    UNAVAILABLE = "unavailable"


class JoinStatus(StrEnum):
    """What the operator has done about a community, kept apart from whether it
    is relevant.

    ``ReviewStatus`` answers "does this belong in the research". This answers
    "have I acted on it" — joined the server, or written it off after looking.
    They move independently: a community can be plainly relevant and not joined
    yet, or joined and turn out to be a dead room, and one field cannot say
    both without losing one of them.

    Nothing here joins anything. The operator joins a server themselves, in
    their own Discord account, and records here that they did.
    """

    NONE = "none"
    JOIN = "join"
    BAD = "bad"


class ReviewStatus(StrEnum):
    """Operator's manual verdict (use cases UC-37 to UC-39).

    Stored separately from any classifier output and treated as authoritative
    for manual filtering, without erasing classification history (use case
    UC-79).
    """

    UNREVIEWED = "unreviewed"
    RELEVANT = "relevant"
    MAYBE = "maybe"
    IRRELEVANT = "irrelevant"
    BLOCKED = "blocked"


class JobStatus(StrEnum):
    """Lifecycle of a discovery job (use cases UC-40, UC-43)."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"


class SourceStatus(StrEnum):
    """Health of an external discovery source (use case UC-60)."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    DISABLED = "disabled"


class KeywordType(StrEnum):
    """How a keyword participates in query generation (design section 31)."""

    PRIMARY = "primary"
    RELATED = "related"
    INDUSTRY = "industry"
    COMPANY = "company"
    COMMUNITY = "community"
    GEOGRAPHIC = "geographic"
    DISCORD = "discord"


class RelevanceBand(StrEnum):
    """Named band for a 0-100 relevance score (docs/CONVENTIONS.md section 7)."""

    EXCELLENT = "excellent"
    STRONG = "strong"
    POSSIBLE = "possible"
    WEAK = "weak"
    IRRELEVANT = "irrelevant"


class SourceType(StrEnum):
    """Where a community was discovered."""

    SEARCH_ENGINE = "search_engine"
    REDDIT = "reddit"
    DIRECTORY = "directory"
    FORUM = "forum"
    WEBSITE = "website"
    MANUAL = "manual"


def relevance_band(score: float) -> RelevanceBand:
    """Map a 0-100 score onto its band.

    The thresholds are the single source of truth for the backend and must stay
    in step with ``frontend/lib/relevance.ts``.
    """
    clamped = min(100.0, max(0.0, score))
    if clamped >= 90:
        return RelevanceBand.EXCELLENT
    if clamped >= 75:
        return RelevanceBand.STRONG
    if clamped >= 60:
        return RelevanceBand.POSSIBLE
    if clamped >= 40:
        return RelevanceBand.WEAK
    return RelevanceBand.IRRELEVANT
