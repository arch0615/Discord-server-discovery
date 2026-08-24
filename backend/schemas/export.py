"""Export request shapes (use cases UC-34 to UC-37)."""

from __future__ import annotations

from enum import StrEnum

#: An export names its columns explicitly rather than serialising whatever the
#: read model happens to hold. A column added to the API is a change to a
#: screen; a column added to an export is a change to whatever the operator
#: feeds it into downstream, so it should be a deliberate edit here.
EXPORT_COLUMNS: tuple[str, ...] = (
    "id",
    "name",
    "guild_id",
    "primary_invite_url",
    "description",
    "occupations",
    "industry",
    "country",
    "language",
    "member_count",
    "online_count",
    "relevance_score",
    "relevance_band",
    "keyword_score",
    "ai_relevance_score",
    "ai_confidence",
    "review_status",
    "invite_status",
    "primary_source",
    "first_discovered_at",
    "last_seen_at",
    "last_validated_at",
)


class ExportFormat(StrEnum):
    """Wire formats an export can be delivered in."""

    CSV = "csv"
    JSON = "json"


#: Ids are accepted in the query string, so the list has to stay short enough
#: to survive a proxy's URL limit. A selection made in the table is at most one
#: page, and the largest page is well under this.
MAX_SELECTED_IDS = 500
