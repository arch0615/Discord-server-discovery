"""Search query generation (use cases UC-08, UC-75, UC-76)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import KeywordType, SourceType
from backend.models.occupation import Keyword, Occupation
from backend.services.discovery.query_generator import (
    QueryGenerator,
    normalise_query,
)
from backend.services.discovery.query_service import QueryService
from backend.services.discovery.templates import (
    TEMPLATES,
    QueryTemplate,
    Slot,
    enabled_templates,
)


def _occupation(name: str = "Warehouse Worker") -> Occupation:
    return Occupation(id=1, name=name, category="Logistics", active=True)


def _keyword(
    text: str,
    keyword_type: KeywordType = KeywordType.PRIMARY,
    priority: int = 5,
    active: bool = True,
) -> Keyword:
    return Keyword(
        id=hash(text) % 100000,
        occupation_id=1,
        keyword=text,
        keyword_type=keyword_type,
        priority=priority,
        active=active,
    )


# ---------------------------------------------------------------------------
# Normalisation and deduplication (use case UC-75)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ('"Warehouse Worker" discord', '"warehouse worker"   discord'),
        ("  spaced  out  ", "spaced out"),
        ("MiXeD Case", "mixed case"),
    ],
)
def test_queries_differing_only_in_case_or_spacing_normalise_together(
    left: str, right: str
) -> None:
    assert normalise_query(left) == normalise_query(right)


def test_the_same_query_from_several_combinations_is_emitted_once() -> None:
    """A term duplicated as both the occupation name and a primary keyword."""
    occupation = _occupation("Warehouse Worker")
    keywords = [
        _keyword("warehouse worker", KeywordType.PRIMARY, priority=8),
        _keyword("Warehouse Worker", KeywordType.PRIMARY, priority=6),
    ]

    queries = QueryGenerator().generate(occupation, keywords)

    normalised = [entry.normalised for entry in queries]
    assert len(normalised) == len(set(normalised))


def test_a_duplicate_keeps_the_higher_priority() -> None:
    occupation = _occupation("Warehouse Worker")
    keywords = [_keyword("warehouse worker", KeywordType.PRIMARY, priority=3)]

    queries = QueryGenerator().generate(occupation, keywords)
    match = next(
        entry for entry in queries if entry.normalised == '"warehouse worker" discord'
    )

    # The occupation name itself scores 10, above the keyword's 3.
    assert match.priority == 100


# ---------------------------------------------------------------------------
# Ranking
# ---------------------------------------------------------------------------


def test_results_are_ranked_highest_priority_first() -> None:
    queries = QueryGenerator().generate(
        _occupation(),
        [
            _keyword("forklift", KeywordType.RELATED, priority=9),
            _keyword("logistics", KeywordType.INDUSTRY, priority=2),
        ],
    )

    priorities = [entry.priority for entry in queries]
    assert priorities == sorted(priorities, reverse=True)


def test_generation_is_deterministic() -> None:
    """A job must be reproducible, so ordering cannot depend on set iteration."""
    occupation = _occupation()
    keywords = [
        _keyword("forklift", KeywordType.RELATED, priority=7),
        _keyword("amazon", KeywordType.COMPANY, priority=6),
        _keyword("picker", KeywordType.RELATED, priority=7),
    ]

    first = [entry.query for entry in QueryGenerator().generate(occupation, keywords)]
    second = [entry.query for entry in QueryGenerator().generate(occupation, keywords)]

    assert first == second


def test_limit_returns_the_highest_priority_queries() -> None:
    keywords = [
        _keyword(f"term {index}", KeywordType.RELATED, priority=index % 10 + 1)
        for index in range(30)
    ]

    limited = QueryGenerator().generate(_occupation(), keywords, limit=5)
    unlimited = QueryGenerator().generate(_occupation(), keywords)

    assert len(limited) == 5
    assert [entry.query for entry in limited] == [entry.query for entry in unlimited[:5]]


# ---------------------------------------------------------------------------
# Slot handling
# ---------------------------------------------------------------------------


def test_inactive_keywords_are_not_used() -> None:
    queries = QueryGenerator().generate(
        _occupation(),
        [_keyword("retired term", KeywordType.RELATED, active=False)],
    )

    assert all("retired term" not in entry.query for entry in queries)


def test_country_templates_are_skipped_when_no_country_is_given() -> None:
    without = QueryGenerator().generate(_occupation(), [])
    with_country = QueryGenerator().generate(_occupation(), [], country="United States")

    assert not any("United States" in entry.query for entry in without)
    assert any("United States" in entry.query for entry in with_country)


def test_company_templates_need_company_keywords() -> None:
    without = QueryGenerator().generate(
        _occupation(), [_keyword("forklift", KeywordType.RELATED)]
    )
    with_company = QueryGenerator().generate(
        _occupation(), [_keyword("amazon", KeywordType.COMPANY, priority=8)]
    )

    assert not any("employees discord" in entry.query for entry in without)
    assert any(entry.query == '"amazon" employees discord' for entry in with_company)


def test_an_occupation_with_no_keywords_still_produces_queries() -> None:
    """The occupation name alone is enough to search for."""
    queries = QueryGenerator().generate(_occupation("Cashier"), [])

    assert len(queries) > 0
    assert any(entry.query == '"cashier" discord' for entry in queries)


def test_community_terms_are_capped() -> None:
    """Every community term against every occupation term would explode."""
    community = [
        _keyword(f"community {index}", KeywordType.COMMUNITY, priority=5)
        for index in range(20)
    ]

    queries = QueryGenerator().generate(_occupation(), community)

    used = {
        entry.query.split('" ')[1].rsplit(" discord", 1)[0]
        for entry in queries
        if entry.template_label == "occupation + community term"
    }
    assert len(used) <= 3


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------


def test_invite_page_templates_are_disabled_by_default() -> None:
    """Discord invite pages are largely unindexed; these would burn budget."""
    disabled = [template for template in TEMPLATES if not template.enabled]

    assert {template.label for template in disabled} == {
        "invite domain + keyword",
        "invite path + keyword",
    }
    assert all(template.caveat for template in disabled)


def test_every_enabled_template_renders_from_its_declared_slots() -> None:
    values = dict.fromkeys(Slot, "value")

    for template in enabled_templates():
        assert template.render(values) is not None


def test_a_template_returns_none_when_a_slot_is_missing() -> None:
    template = QueryTemplate(
        pattern='"{occupation}" "{country}" discord',
        slots=frozenset({Slot.OCCUPATION, Slot.COUNTRY}),
        weight=5,
        label="test",
    )

    assert template.render({Slot.OCCUPATION: "cashier"}) is None


# ---------------------------------------------------------------------------
# Persistence and scheduling (use case UC-76)
# ---------------------------------------------------------------------------


async def test_persisting_the_same_query_twice_reuses_the_row(
    db_session: AsyncSession,
) -> None:
    occupation = Occupation(name="Warehouse Worker", category="Logistics")
    db_session.add(occupation)
    await db_session.flush()
    service = QueryService(db_session)
    generated = QueryGenerator().generate(occupation, [], limit=5)

    _, first_created = await service.persist(occupation.id, generated)
    rows, second_created = await service.persist(occupation.id, generated)

    assert first_created == 5
    assert second_created == 0
    assert len(rows) == 5


async def test_regenerating_does_not_reset_performance_counters(
    db_session: AsyncSession,
) -> None:
    """The queries table's whole value is its accumulated history."""
    occupation = Occupation(name="Cashier", category="Retail")
    db_session.add(occupation)
    await db_session.flush()
    service = QueryService(db_session)
    generated = QueryGenerator().generate(occupation, [], limit=2)
    rows, _ = await service.persist(occupation.id, generated)

    await service.record_run(rows[0], result_count=40, servers_found=9, relevant_servers=7)

    rows_again, _ = await service.persist(occupation.id, generated)
    same = next(row for row in rows_again if row.id == rows[0].id)
    assert same.run_count == 1
    assert same.result_count == 40
    assert same.relevant_servers == 7


async def test_recently_run_queries_are_skipped(db_session: AsyncSession) -> None:
    occupation = Occupation(name="Grocery Clerk", category="Retail")
    db_session.add(occupation)
    await db_session.flush()
    service = QueryService(db_session)
    rows, _ = await service.persist(
        occupation.id, QueryGenerator().generate(occupation, [], limit=4)
    )
    now = datetime.now(UTC)
    rows[0].last_run_at = now - timedelta(hours=1)
    await db_session.flush()

    due, skipped = service.select_due(rows, limit=10, now=now)

    assert skipped == 1
    assert rows[0] not in due


async def test_force_ignores_the_interval(db_session: AsyncSession) -> None:
    occupation = Occupation(name="Stock Clerk", category="Retail")
    db_session.add(occupation)
    await db_session.flush()
    service = QueryService(db_session)
    rows, _ = await service.persist(
        occupation.id, QueryGenerator().generate(occupation, [], limit=3)
    )
    now = datetime.now(UTC)
    for row in rows:
        row.last_run_at = now - timedelta(minutes=5)
    await db_session.flush()

    due, skipped = service.select_due(rows, limit=10, force=True, now=now)

    assert skipped == 0
    assert len(due) == 3


async def test_a_query_older_than_the_interval_is_due(db_session: AsyncSession) -> None:
    occupation = Occupation(name="Packaging Worker", category="Manufacturing")
    db_session.add(occupation)
    await db_session.flush()
    service = QueryService(db_session)
    rows, _ = await service.persist(
        occupation.id, QueryGenerator().generate(occupation, [], limit=2)
    )
    now = datetime.now(UTC)
    rows[0].last_run_at = now - timedelta(hours=13)
    await db_session.flush()

    due, skipped = service.select_due(rows, limit=10, now=now)

    assert skipped == 0
    assert rows[0] in due


async def test_selection_respects_the_query_budget(db_session: AsyncSession) -> None:
    occupation = Occupation(name="Restaurant Server", category="Hospitality")
    db_session.add(occupation)
    await db_session.flush()
    service = QueryService(db_session)
    rows, _ = await service.persist(
        occupation.id, QueryGenerator().generate(occupation, [], limit=10)
    )

    due, _ = service.select_due(rows, limit=3)

    assert len(due) == 3
    # Highest priority first, so a small budget spends on the best queries.
    assert due == sorted(due, key=lambda row: -row.priority)


async def test_inactive_queries_are_never_selected(db_session: AsyncSession) -> None:
    occupation = Occupation(name="Parking Attendant", category="Hospitality")
    db_session.add(occupation)
    await db_session.flush()
    service = QueryService(db_session)
    rows, _ = await service.persist(
        occupation.id, QueryGenerator().generate(occupation, [], limit=3)
    )
    for row in rows:
        row.active = False
    await db_session.flush()

    due, _ = service.select_due(rows, limit=10)

    assert due == []


async def test_generation_for_an_unknown_occupation_is_404(
    db_session: AsyncSession,
) -> None:
    from backend.core.errors import NotFoundError

    with pytest.raises(NotFoundError):
        await QueryService(db_session).generate_for_occupation(999999)


async def test_stored_priority_is_within_the_column_range(
    db_session: AsyncSession,
) -> None:
    """The generator scores 1-100; the column stores 1-10 with a CHECK."""
    occupation = Occupation(name="Material Handler", category="Logistics")
    db_session.add(occupation)
    await db_session.flush()
    service = QueryService(db_session)

    rows, _ = await service.persist(
        occupation.id, QueryGenerator().generate(occupation, [], limit=20)
    )

    assert all(1 <= row.priority <= 10 for row in rows)


def test_source_type_is_carried_through() -> None:
    queries = QueryGenerator(source_type=SourceType.REDDIT).generate(_occupation(), [])

    assert all(entry.source_type is SourceType.REDDIT for entry in queries)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


async def test_preview_shows_queries_without_storing_them(
    admin_client: object, db_session: AsyncSession
) -> None:
    """An operator must be able to see the effect of a keyword change first."""
    from sqlalchemy import func, select

    from backend.models.discovery import SearchQuery

    occupation = Occupation(name="Warehouse Worker", category="Logistics")
    db_session.add(occupation)
    await db_session.flush()
    db_session.add_all(
        [
            Keyword(
                occupation_id=occupation.id,
                keyword=term,
                keyword_type=KeywordType.RELATED,
                priority=8,
            )
            for term in ("forklift", "picker", "packer", "fulfillment center")
        ]
        + [
            Keyword(
                occupation_id=occupation.id,
                keyword=term,
                keyword_type=KeywordType.COMPANY,
                priority=7,
            )
            for term in ("amazon", "ups")
        ]
    )
    await db_session.flush()

    response = await admin_client.get(  # type: ignore[attr-defined]
        "/api/queries/preview",
        params={"occupation_id": occupation.id, "country": "United States", "limit": 10},
    )

    assert response.status_code == 200
    body = response.json()
    # More were generated than the preview returns, so the cap is exercised.
    assert body["total_generated"] > 10
    assert len(body["queries"]) == 10
    assert body["queries"][0]["priority"] >= body["queries"][-1]["priority"]

    stored = (
        await db_session.execute(select(func.count()).select_from(SearchQuery))
    ).scalar_one()
    assert stored == 0


async def test_preview_requires_a_session(api_client: object) -> None:
    response = await api_client.get(  # type: ignore[attr-defined]
        "/api/queries/preview", params={"occupation_id": 1}
    )

    assert response.status_code == 401


async def test_query_performance_is_null_before_the_first_run(
    admin_client: object, db_session: AsyncSession
) -> None:
    occupation = Occupation(name="Cashier", category="Retail")
    db_session.add(occupation)
    await db_session.flush()
    service = QueryService(db_session)
    await service.persist(occupation.id, QueryGenerator().generate(occupation, [], limit=2))

    rows = (await admin_client.get("/api/queries")).json()["items"]  # type: ignore[attr-defined]

    # Null, not zero: never executed is not the same as executed and useless.
    assert all(row["performance"] is None for row in rows)


async def test_query_performance_reflects_relevant_servers_not_raw_results(
    admin_client: object, db_session: AsyncSession
) -> None:
    occupation = Occupation(name="Grocery Clerk", category="Retail")
    db_session.add(occupation)
    await db_session.flush()
    service = QueryService(db_session)
    rows, _ = await service.persist(
        occupation.id, QueryGenerator().generate(occupation, [], limit=2)
    )
    # One query returns lots of pages and almost nothing useful; the other
    # returns fewer pages and several relevant communities.
    await service.record_run(rows[0], result_count=900, servers_found=25, relevant_servers=1)
    await service.record_run(rows[1], result_count=480, servers_found=74, relevant_servers=51)
    await db_session.flush()

    items = (await admin_client.get("/api/queries")).json()["items"]  # type: ignore[attr-defined]
    by_id = {row["id"]: row for row in items}

    assert by_id[rows[1].id]["performance"] > by_id[rows[0].id]["performance"]
    # And the better query sorts first.
    assert items[0]["id"] == rows[1].id
