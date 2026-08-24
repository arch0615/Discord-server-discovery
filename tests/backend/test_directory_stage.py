"""The directory browse stage (use cases UC-14, UC-42)."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import KeywordType, SourceType
from backend.models.discovery import DiscoveryJob, SearchResult
from backend.models.occupation import Keyword, Occupation
from sources.base import SearchResultItem
from sources.directory.base import DirectoryBlocked
from sources.errors import ProviderUnavailable
from workers.discovery.directories import (
    browse_all_directories_for,
    browse_directory_for,
)


async def _occupation(session: AsyncSession) -> Occupation:
    occupation = Occupation(name="Warehouse Worker", category="Logistics", active=True)
    session.add(occupation)
    await session.flush()
    session.add(
        Keyword(
            occupation_id=occupation.id,
            keyword="forklift",
            keyword_type=KeywordType.PRIMARY,
            priority=8,
        )
    )
    await session.flush()
    return occupation


def _item(index: int) -> SearchResultItem:
    return SearchResultItem(
        title=None,
        url=f"https://directory.test/servers/s{index}",
        snippet=None,
        rank=index,
        source_type=SourceType.DIRECTORY,
        raw={"directory": "stub", "tag": "Work"},
    )


class _StubDirectory:
    """Stands in for an adapter, recording what it was asked for."""

    name = "stub"
    source_type = SourceType.DIRECTORY

    def __init__(
        self, items: list[SearchResultItem] | None = None, error: Exception | None = None
    ) -> None:
        self.items = items or []
        self.error = error
        self.closed = False
        self.tags_asked: tuple[str, ...] | None = None
        self.terms_seen: list[str] | None = None

        from backend.core.config import Settings

        self.settings = Settings(directory_max_results=25)

    def tags_for(self, terms: list[str]) -> tuple[str, ...]:
        self.terms_seen = terms
        return ("Work",)

    async def browse(
        self, *, tags: tuple[str, ...] | None = None, limit: int = 50
    ) -> list[SearchResultItem]:
        self.tags_asked = tags
        self.limit_asked = limit
        if self.error is not None:
            raise self.error
        return self.items

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch):
    """Install a stub adapter under the name "stub"."""

    def install(adapter: _StubDirectory) -> _StubDirectory:
        import sources.registry
        import workers.discovery.directories as module

        monkeypatch.setattr(
            module, "directory_for", lambda name: adapter if name == "stub" else None
        )
        monkeypatch.setattr(module, "directory_names", lambda: ("stub",))
        monkeypatch.setattr(sources.registry, "directory_names", lambda: ("stub",))
        return adapter

    return install


# ---------------------------------------------------------------------------
# The happy path
# ---------------------------------------------------------------------------


async def test_found_links_are_stored_as_results(
    db_session: AsyncSession, stub, no_enqueue: None
) -> None:
    adapter = stub(_StubDirectory(items=[_item(1), _item(2)]))
    occupation = await _occupation(db_session)

    result = await browse_directory_for(db_session, "stub", occupation.id)

    assert result.ok is True
    assert result.counts == {"found": 2, "stored": 2}

    rows = (await db_session.execute(select(SearchResult))).scalars().all()
    assert {row.url for row in rows} == {item.url for item in adapter.items}
    assert all(row.source_type is SourceType.DIRECTORY for row in rows)


async def test_the_occupations_keywords_choose_the_tags(
    db_session: AsyncSession, stub, no_enqueue: None
) -> None:
    """A directory's tags are its vocabulary; the occupation picks among them."""
    adapter = stub(_StubDirectory(items=[_item(1)]))
    occupation = await _occupation(db_session)

    await browse_directory_for(db_session, "stub", occupation.id)

    assert adapter.tags_asked == ("Work",)
    assert adapter.terms_seen is not None
    assert "Warehouse Worker" in adapter.terms_seen
    assert "forklift" in adapter.terms_seen


async def test_the_result_limit_comes_from_configuration(
    db_session: AsyncSession, stub, no_enqueue: None
) -> None:
    """A directory is effectively unbounded; the budget makes a run finish."""
    adapter = stub(_StubDirectory(items=[_item(1)]))
    occupation = await _occupation(db_session)

    await browse_directory_for(db_session, "stub", occupation.id)

    assert adapter.limit_asked == 25


async def test_an_explicit_limit_overrides_it(
    db_session: AsyncSession, stub, no_enqueue: None
) -> None:
    adapter = stub(_StubDirectory(items=[_item(1)]))
    occupation = await _occupation(db_session)

    await browse_directory_for(db_session, "stub", occupation.id, limit=3)

    assert adapter.limit_asked == 3


async def test_the_job_counter_records_what_was_found(
    db_session: AsyncSession, stub, no_enqueue: None
) -> None:
    stub(_StubDirectory(items=[_item(1), _item(2), _item(3)]))
    occupation = await _occupation(db_session)
    job = DiscoveryJob(occupation_id=occupation.id)
    db_session.add(job)
    await db_session.flush()

    await browse_directory_for(db_session, "stub", occupation.id, job.id)
    await db_session.refresh(job)

    assert job.search_results == 3


async def test_the_adapter_is_always_closed(
    db_session: AsyncSession, stub, no_enqueue: None
) -> None:
    """Each holds an HTTP client, and one of them holds a browser."""
    adapter = stub(_StubDirectory(items=[_item(1)]))
    occupation = await _occupation(db_session)

    await browse_directory_for(db_session, "stub", occupation.id)

    assert adapter.closed is True


async def test_running_twice_stores_each_link_once(
    db_session: AsyncSession, stub, no_enqueue: None
) -> None:
    """Tasks are acknowledged late, so every stage must tolerate a second run."""
    stub(_StubDirectory(items=[_item(1), _item(2)]))
    occupation = await _occupation(db_session)
    job = DiscoveryJob(occupation_id=occupation.id)
    db_session.add(job)
    await db_session.flush()

    await browse_directory_for(db_session, "stub", occupation.id, job.id)
    await browse_directory_for(db_session, "stub", occupation.id, job.id)

    rows = (await db_session.execute(select(SearchResult))).scalars().all()
    assert len(rows) == 2


# ---------------------------------------------------------------------------
# Refusals and failures (use case UC-42)
# ---------------------------------------------------------------------------


async def test_a_blocked_directory_is_an_answer_not_a_failure(
    db_session: AsyncSession, stub, no_enqueue: None
) -> None:
    """A site declining to be read is a fact about that site, not a fault."""
    adapter = stub(_StubDirectory(error=DirectoryBlocked("challenge served", provider="stub")))
    occupation = await _occupation(db_session)

    result = await browse_directory_for(db_session, "stub", occupation.id)

    assert result.ok is True
    assert result.counts == {"found": 0}
    assert "challenge" in (result.error or "")
    assert adapter.closed is True


async def test_a_blocked_directory_is_counted_as_an_error_on_the_job(
    db_session: AsyncSession, stub, no_enqueue: None
) -> None:
    """The operator should see that a source produced nothing, and why."""
    stub(_StubDirectory(error=DirectoryBlocked("challenge", provider="stub")))
    occupation = await _occupation(db_session)
    job = DiscoveryJob(occupation_id=occupation.id)
    db_session.add(job)
    await db_session.flush()

    await browse_directory_for(db_session, "stub", occupation.id, job.id)
    await db_session.refresh(job)

    assert job.errors == 1


async def test_a_provider_failure_is_reported_as_not_ok(
    db_session: AsyncSession, stub, no_enqueue: None
) -> None:
    """An outage is retryable in a way a refusal is not."""
    stub(_StubDirectory(error=ProviderUnavailable("timed out", provider="stub")))
    occupation = await _occupation(db_session)

    result = await browse_directory_for(db_session, "stub", occupation.id)

    assert result.ok is False
    assert "timed out" in (result.error or "")


async def test_an_unknown_directory_is_reported_rather_than_raised(
    db_session: AsyncSession, stub, no_enqueue: None
) -> None:
    stub(_StubDirectory())
    occupation = await _occupation(db_session)

    result = await browse_directory_for(db_session, "nonexistent", occupation.id)

    assert result.ok is False
    assert "No directory adapter" in (result.error or "")


async def test_an_unknown_occupation_is_reported_rather_than_raised(
    db_session: AsyncSession, stub, no_enqueue: None
) -> None:
    stub(_StubDirectory())

    result = await browse_directory_for(db_session, "stub", 999_999)

    assert result.ok is False
    assert "No occupation" in (result.error or "")


async def test_a_directory_finding_nothing_is_not_an_error(
    db_session: AsyncSession, stub, no_enqueue: None
) -> None:
    stub(_StubDirectory(items=[]))
    occupation = await _occupation(db_session)

    result = await browse_directory_for(db_session, "stub", occupation.id)

    assert result.ok is True
    assert result.counts == {"found": 0, "stored": 0}


# ---------------------------------------------------------------------------
# Fan-out
# ---------------------------------------------------------------------------


async def test_every_directory_gets_its_own_task(
    db_session: AsyncSession, stub, no_enqueue: None
) -> None:
    """One being slow or blocked must not hold up the others."""
    stub(_StubDirectory())
    occupation = await _occupation(db_session)

    result = await browse_all_directories_for(db_session, occupation.id)

    assert result.counts == {"queued": 1}
