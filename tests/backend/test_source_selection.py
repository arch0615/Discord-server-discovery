"""A job's chosen sources decide what actually runs (use cases UC-09, UC-42)."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import KeywordType, SourceType
from backend.core.errors import ConflictError
from backend.models.discovery import SearchQuery
from backend.models.occupation import Keyword, Occupation
from backend.schemas.discovery import DiscoveryStartRequest
from backend.services.discovery.orchestrator import DiscoveryOrchestrator, _split_budget
from backend.services.discovery.templates import templates_for


async def _occupation(session: AsyncSession) -> Occupation:
    occupation = Occupation(name="Warehouse Worker", category="Logistics", active=True)
    session.add(occupation)
    await session.flush()
    session.add(
        Keyword(
            occupation_id=occupation.id,
            keyword="warehouse workers",
            keyword_type=KeywordType.PRIMARY,
            priority=9,
        )
    )
    await session.flush()
    return occupation


async def _prepare(session: AsyncSession, **overrides: object) -> list[SearchQuery]:
    occupation = await _occupation(session)
    request = DiscoveryStartRequest.model_validate(
        {"occupation_id": occupation.id, "sources": ["search_engine"], "max_queries": 6}
        | overrides
    )
    prepared = await DiscoveryOrchestrator(session).prepare(request)
    rows = (
        (
            await session.execute(
                select(SearchQuery).where(SearchQuery.id.in_(prepared.query_ids))
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


# ---------------------------------------------------------------------------
# Template selection
# ---------------------------------------------------------------------------


def test_site_scoped_templates_are_dropped_for_reddit() -> None:
    """`site:reddit.com "x"` asks Reddit for posts containing that literal text."""
    patterns = [template.pattern for template in templates_for(SourceType.REDDIT)]

    assert patterns
    assert not any(pattern.startswith("site:") for pattern in patterns)


def test_a_search_engine_keeps_its_site_scoped_templates() -> None:
    patterns = [template.pattern for template in templates_for(SourceType.SEARCH_ENGINE)]

    assert any(pattern.startswith("site:reddit.com") for pattern in patterns)


# ---------------------------------------------------------------------------
# Budget
# ---------------------------------------------------------------------------


def test_a_budget_splits_evenly_across_sources() -> None:
    assert _split_budget([SourceType.SEARCH_ENGINE, SourceType.REDDIT], 10) == {
        SourceType.SEARCH_ENGINE: 5,
        SourceType.REDDIT: 5,
    }


def test_a_budget_remainder_is_spent_not_dropped() -> None:
    """A budget of 5 across 2 sources must run 5 queries, not 4."""
    split = _split_budget([SourceType.SEARCH_ENGINE, SourceType.REDDIT], 5)

    assert sum(split.values()) == 5
    assert split[SourceType.SEARCH_ENGINE] == 3


def test_no_sources_is_an_empty_plan_not_a_crash() -> None:
    assert _split_budget([], 10) == {}


# ---------------------------------------------------------------------------
# Preparation
# ---------------------------------------------------------------------------


async def test_queries_are_generated_for_each_chosen_source(
    db_session: AsyncSession,
) -> None:
    rows = await _prepare(db_session, sources=["search_engine", "reddit"])

    assert {row.source_type for row in rows} == {
        SourceType.SEARCH_ENGINE,
        SourceType.REDDIT,
    }


async def test_choosing_only_reddit_generates_only_reddit_queries(
    db_session: AsyncSession,
) -> None:
    rows = await _prepare(db_session, sources=["reddit"])

    assert rows
    assert {row.source_type for row in rows} == {SourceType.REDDIT}
    assert not any(row.query.startswith("site:") for row in rows)


async def test_the_budget_is_shared_rather_than_doubled(
    db_session: AsyncSession,
) -> None:
    """Two sources at max_queries=6 must run 6 queries in total, not 12."""
    rows = await _prepare(db_session, sources=["search_engine", "reddit"], max_queries=6)

    assert len(rows) == 6


async def test_an_unconfigured_source_is_refused_at_launch(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Better than a job that completes having done nothing, with no reason given."""
    monkeypatch.delenv("REDDIT_CLIENT_ID", raising=False)
    monkeypatch.delenv("REDDIT_CLIENT_SECRET", raising=False)

    from backend.core.config import get_settings

    get_settings.cache_clear()

    with pytest.raises(ConflictError) as raised:
        await _prepare(db_session, sources=["reddit"])

    assert "None of the selected sources (reddit)" in str(raised.value)
    assert "Add the missing credentials" in str(raised.value)

    get_settings.cache_clear()


async def test_one_unconfigured_source_does_not_stop_the_others(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One source failing must never fail a whole job (use case UC-42)."""
    monkeypatch.delenv("REDDIT_CLIENT_ID", raising=False)

    from backend.core.config import get_settings

    get_settings.cache_clear()

    rows = await _prepare(db_session, sources=["search_engine", "reddit"])

    assert rows
    assert {row.source_type for row in rows} == {SourceType.SEARCH_ENGINE}

    get_settings.cache_clear()


async def test_a_source_that_cannot_answer_queries_is_not_queued(
    db_session: AsyncSession,
) -> None:
    """Crawled sources have no adapter to run a query; queueing one is dead work."""
    rows = await _prepare(db_session, sources=["search_engine", "directory"])

    assert rows
    assert {row.source_type for row in rows} == {SourceType.SEARCH_ENGINE}


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


async def test_a_query_runs_against_its_own_source(db_session: AsyncSession) -> None:
    """A Reddit query must not be sent to the web search provider."""
    from sources.registry import provider_for

    assert provider_for(SourceType.REDDIT).name == "reddit"
    assert provider_for(SourceType.SEARCH_ENGINE).name == "brave"
    assert provider_for(SourceType.MANUAL) is None
