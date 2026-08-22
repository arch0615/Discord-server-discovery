"""Schema validation behaviour.

These cover the rules that carry product meaning, not Pydantic's own plumbing.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from backend.core.enums import RelevanceBand, relevance_band
from backend.schemas.common import MAX_PAGE_SIZE, Page, PaginationParams
from backend.schemas.discovery import DiscoveryJobRead, DiscoveryStartRequest
from backend.schemas.keyword import KeywordBulkCreate, KeywordCreate
from backend.schemas.server import DiscordServerRead, ServerFilters


def _server(**overrides: object) -> DiscordServerRead:
    base: dict[str, object] = {
        "id": 1,
        "name": "Warehouse Hub",
        "description": None,
        "icon_url": None,
        "member_count": None,
        "online_count": None,
        "language": "English",
        "language_confidence": 0.96,
        "country": "US",
        "country_confidence": 0.88,
        "keyword_score": 70.0,
        "ai_relevance_score": 92.0,
        "ai_confidence": 0.93,
        "relevance_score": 88.0,
        "primary_invite_url": "https://discord.gg/example",
        "industry": "Logistics",
        "primary_source": "reddit",
        "first_discovered_at": datetime.now(UTC),
        "last_seen_at": datetime.now(UTC),
        "last_validated_at": None,
    }
    return DiscordServerRead.model_validate(base | overrides)


# --------------------------------------------------------------------------
# Relevance banding
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (100, RelevanceBand.EXCELLENT),
        (90, RelevanceBand.EXCELLENT),
        (89.9, RelevanceBand.STRONG),
        (75, RelevanceBand.STRONG),
        (74.9, RelevanceBand.POSSIBLE),
        (60, RelevanceBand.POSSIBLE),
        (59.9, RelevanceBand.WEAK),
        (40, RelevanceBand.WEAK),
        (39.9, RelevanceBand.IRRELEVANT),
        (0, RelevanceBand.IRRELEVANT),
    ],
)
def test_relevance_band_boundaries(score: float, expected: RelevanceBand) -> None:
    assert relevance_band(score) is expected


def test_server_exposes_its_band_so_the_ui_never_rederives_it() -> None:
    assert _server(relevance_score=92).relevance_band is RelevanceBand.EXCELLENT
    assert _server(relevance_score=41).relevance_band is RelevanceBand.WEAK


# --------------------------------------------------------------------------
# Nullable counts must stay distinct from zero (use case UC-31)
# --------------------------------------------------------------------------


def test_absent_member_count_is_null_not_zero() -> None:
    server = _server(member_count=None)

    assert server.member_count is None
    assert server.model_dump()["member_count"] is None


def test_zero_members_is_a_distinct_legal_value() -> None:
    assert _server(member_count=0).member_count == 0


def test_negative_member_count_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _server(member_count=-1)


# --------------------------------------------------------------------------
# Relevance is three stored inputs plus one derived score
# --------------------------------------------------------------------------


def test_skipped_ai_classification_is_null_not_zero() -> None:
    server = _server(ai_relevance_score=None, ai_confidence=None, relevance_score=22)

    assert server.ai_relevance_score is None
    assert server.ai_confidence is None
    assert server.keyword_score == 70.0


@pytest.mark.parametrize("field", ["keyword_score", "relevance_score"])
def test_scores_are_bounded_to_0_100(field: str) -> None:
    with pytest.raises(ValidationError):
        _server(**{field: 101})
    with pytest.raises(ValidationError):
        _server(**{field: -1})


def test_confidence_is_bounded_to_0_1() -> None:
    with pytest.raises(ValidationError):
        _server(ai_confidence=1.5)


# --------------------------------------------------------------------------
# Keyword normalisation
# --------------------------------------------------------------------------


def test_keyword_is_normalised_for_matching() -> None:
    keyword = KeywordCreate(occupation_id=1, keyword="  Warehouse   WORKER ")

    assert keyword.keyword == "warehouse worker"


def test_bulk_keywords_drop_duplicates_after_normalising() -> None:
    bulk = KeywordBulkCreate(
        occupation_id=1,
        keywords=["Amazon", "amazon", "  AMAZON ", "UPS", "ups"],
    )

    assert bulk.keywords == ["amazon", "ups"]


def test_bulk_keywords_are_capped() -> None:
    with pytest.raises(ValidationError):
        KeywordBulkCreate(occupation_id=1, keywords=[f"kw{i}" for i in range(501)])


# --------------------------------------------------------------------------
# Pagination
# --------------------------------------------------------------------------


def test_page_derives_page_count() -> None:
    assert Page[int].build(items=[], total=137, page=1, page_size=50).pages == 3
    assert Page[int].build(items=[], total=0, page=1, page_size=50).pages == 0
    assert Page[int].build(items=[], total=50, page=1, page_size=50).pages == 1


def test_page_size_is_capped_so_a_client_cannot_request_the_whole_table() -> None:
    with pytest.raises(ValidationError):
        PaginationParams(page=1, page_size=MAX_PAGE_SIZE + 1)


def test_offset_is_derived_from_page_and_size() -> None:
    assert PaginationParams(page=3, page_size=25).offset == 50


# --------------------------------------------------------------------------
# Discovery
# --------------------------------------------------------------------------


def test_discovery_requires_at_least_one_source() -> None:
    with pytest.raises(ValidationError):
        DiscoveryStartRequest(occupation_id=1, sources=[])


def test_discovery_query_count_is_capped() -> None:
    with pytest.raises(ValidationError):
        DiscoveryStartRequest(occupation_id=1, sources=["reddit"], max_queries=501)


def test_discovery_does_not_force_refresh_by_default() -> None:
    request = DiscoveryStartRequest(occupation_id=1, sources=["reddit"])

    assert request.force_refresh is False


def _job(**overrides: object) -> DiscoveryJobRead:
    base: dict[str, object] = {
        "id": 1,
        "status": "running",
        "occupation_id": 1,
        "occupation_name": "Warehouse Worker",
        "country": "US",
        "language": "English",
        "started_at": datetime.now(UTC),
        "completed_at": None,
    }
    return DiscoveryJobRead.model_validate(base | overrides)


def test_job_progress_is_derived_and_safe_when_no_queries_planned() -> None:
    assert _job(queries_total=100, queries_processed=68).progress == pytest.approx(0.68)
    assert _job(queries_total=0, queries_processed=0).progress == 0.0


def test_job_progress_never_exceeds_one() -> None:
    assert _job(queries_total=10, queries_processed=15).progress == 1.0


@pytest.mark.parametrize(
    ("status", "terminal"),
    [
        ("queued", False),
        ("running", False),
        ("completed", True),
        ("stopped", True),
        ("failed", True),
    ],
)
def test_job_terminal_state(status: str, terminal: bool) -> None:
    assert _job(status=status).is_terminal is terminal


# --------------------------------------------------------------------------
# Filters
# --------------------------------------------------------------------------


def test_filters_default_to_relevance_descending() -> None:
    filters = ServerFilters()

    assert filters.sort == "relevance_score"
    assert filters.order == "desc"


def test_filter_order_rejects_anything_but_asc_or_desc() -> None:
    with pytest.raises(ValidationError):
        ServerFilters(order="sideways")


def test_unknown_request_field_is_rejected_rather_than_ignored() -> None:
    with pytest.raises(ValidationError):
        KeywordCreate(occupation_id=1, keyword="x", keyord_type="primary")
