"""The discovery pipeline end to end (use cases UC-09, UC-40, UC-100).

Drives every stage in order with all external services mocked, so the wiring
between them is exercised: search results become crawled pages, pages become
invites, invites become validated communities, and communities become scored
records — with the job's counters tracking it.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import InviteStatus, JobStatus, KeywordType, SourceType
from backend.models.discovery import DiscoveryJob, SearchQuery, SearchResult
from backend.models.occupation import Keyword, Occupation
from backend.models.server import DiscordInvite, DiscordServer, ServerOccupation
from backend.services.discovery.orchestrator import DiscoveryOrchestrator, bump
from workers.classification.classify import classify_server_for
from workers.crawler.crawl import fetch_page_for
from workers.discord.extract import extract_from_result_for
from workers.discord.validate import validate_invite_for
from workers.discovery.pipeline import finalise_jobs_for, start_discovery_for
from workers.discovery.search import run_query_for

LISTING_PAGE = """
<html><head><title>Discord servers for warehouse workers</title></head>
<body>
  <p>Amazon fulfilment centre night shift crew, talking about shifts and pay.</p>
  <a href="https://discord.gg/warehouse1">Join the warehouse workers Discord</a>
</body></html>
"""

SEARCH_RESPONSE = {
    "web": {
        "results": [
            {
                "title": "Discord servers for warehouse workers",
                "url": "https://example.test/list",
                "description": "A directory of communities for warehouse staff.",
            }
        ]
    }
}

DISCORD_INVITE = {
    "code": "warehouse1",
    "approximate_member_count": 4821,
    "approximate_presence_count": 310,
    "guild": {
        "id": "555666777",
        "name": "Amazon FC Night Shift",
        "description": "Community for fulfilment centre employees.",
        "icon": "abc123",
    },
}


@pytest.fixture(autouse=True)
def _stop_chaining(no_enqueue: None) -> None:
    """These tests drive the stages explicitly, one at a time."""


@pytest.fixture
def _mocked_world(monkeypatch: pytest.MonkeyPatch) -> None:
    """Search, the open web, Discord, and the classifier, all stubbed."""
    from classification.ai import registry
    from classification.ai.null_classifier import NullClassifier
    from sources.crawler import fetcher as fetcher_module
    from sources.crawler import robots as robots_module
    from sources.discord import validator as validator_module
    from sources.search import brave as brave_module

    def page_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        return httpx.Response(200, text=LISTING_PAGE, headers={"content-type": "text/html"})

    def build_page_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(page_handler))

    def build_search_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json=SEARCH_RESPONSE)
            )
        )

    def build_discord_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json=DISCORD_INVITE)
            )
        )

    monkeypatch.setattr(fetcher_module, "build_client", build_page_client)
    monkeypatch.setattr(robots_module, "build_client", build_page_client)
    monkeypatch.setattr(brave_module, "build_client", build_search_client)
    monkeypatch.setattr(validator_module, "build_client", build_discord_client)
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "test-key")

    from backend.core.config import Settings, get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(
        "sources.search.brave.get_settings",
        lambda: Settings(
            brave_search_api_key="test-key",
            search_requests_per_minute=6000,
            search_daily_request_limit=0,
        ),
    )
    monkeypatch.setattr(
        "sources.discord.validator.get_settings",
        lambda: Settings(
            discord_validation_requests_per_minute=6000,
            discord_validation_daily_limit=0,
        ),
    )
    # No AI key in tests; keyword scoring still runs.
    monkeypatch.setattr(registry, "build_classifier", lambda *a, **k: NullClassifier())


async def _occupation(session: AsyncSession) -> Occupation:
    occupation = Occupation(name="Warehouse Worker", category="Logistics", active=True)
    session.add(occupation)
    await session.flush()
    session.add_all(
        [
            Keyword(
                occupation_id=occupation.id,
                keyword="warehouse workers",
                keyword_type=KeywordType.PRIMARY,
                priority=9,
            ),
            Keyword(
                occupation_id=occupation.id,
                keyword="amazon",
                keyword_type=KeywordType.COMPANY,
                priority=8,
            ),
        ]
    )
    await session.flush()
    return occupation


# ---------------------------------------------------------------------------
# Job preparation
# ---------------------------------------------------------------------------


async def test_starting_a_job_generates_and_queues_queries(
    db_session: AsyncSession,
) -> None:
    occupation = await _occupation(db_session)

    result = await start_discovery_for(
        db_session,
        {
            "occupation_id": occupation.id,
            "country": "United States",
            "sources": ["search_engine"],
            "max_queries": 5,
            "min_relevance": 60,
        },
    )

    assert result.ok is True
    assert result.counts["queued"] == 5
    assert result.counts["generated"] > 5

    job = await db_session.get(DiscoveryJob, result.ids[0])
    assert job is not None
    assert job.status is JobStatus.RUNNING
    assert job.queries_total == 5


async def test_a_job_with_nothing_due_says_so_instead_of_finishing_silently(
    db_session: AsyncSession,
) -> None:
    """Every query ran recently — worth stating at launch."""
    occupation = await _occupation(db_session)
    first = await start_discovery_for(
        db_session,
        {"occupation_id": occupation.id, "sources": ["search_engine"], "max_queries": 3},
    )
    assert first.counts["queued"] == 3

    # Mark them as just-run.
    from datetime import UTC, datetime

    queries = (await db_session.execute(select(SearchQuery))).scalars().all()
    for query in queries:
        query.last_run_at = datetime.now(UTC)
    await db_session.flush()

    second = await start_discovery_for(
        db_session,
        {"occupation_id": occupation.id, "sources": ["search_engine"], "max_queries": 3},
    )

    assert second.counts["queued"] == 0
    assert second.counts["skipped_recent"] > 0
    job = await db_session.get(DiscoveryJob, second.ids[0])
    assert job is not None
    assert job.status is JobStatus.COMPLETED
    assert job.last_error is not None
    assert "force_refresh" in job.last_error


async def test_an_inactive_occupation_is_rejected(db_session: AsyncSession) -> None:
    from backend.core.errors import ConflictError

    occupation = await _occupation(db_session)
    occupation.active = False
    await db_session.flush()

    with pytest.raises(ConflictError):
        await start_discovery_for(
            db_session,
            {"occupation_id": occupation.id, "sources": ["search_engine"]},
        )


async def test_an_unknown_occupation_is_rejected(db_session: AsyncSession) -> None:
    from backend.core.errors import NotFoundError

    with pytest.raises(NotFoundError):
        await start_discovery_for(
            db_session, {"occupation_id": 999_999, "sources": ["search_engine"]}
        )


# ---------------------------------------------------------------------------
# The full chain
# ---------------------------------------------------------------------------


async def test_a_query_becomes_a_scored_community(
    db_session: AsyncSession, _mocked_world: None
) -> None:
    """The whole point: a search query ends as a classified community record."""
    occupation = await _occupation(db_session)
    started = await start_discovery_for(
        db_session,
        {
            "occupation_id": occupation.id,
            "country": "United States",
            "sources": ["search_engine"],
            "max_queries": 1,
            "min_relevance": 60,
        },
    )
    job_id = started.ids[0]

    query = (await db_session.execute(select(SearchQuery).limit(1))).scalar_one()

    # 1. Search
    search = await run_query_for(db_session, query.id, job_id)
    assert search.counts["stored"] == 1
    result_id = search.ids[0]

    # 2. Crawl
    crawl = await fetch_page_for(db_session, result_id)
    assert crawl.counts["fetched"] == 1

    # 3. Extract
    extract = await extract_from_result_for(db_session, result_id)
    assert extract.counts["invites_found"] == 1
    assert extract.counts["servers_created"] == 1

    invite = (await db_session.execute(select(DiscordInvite).limit(1))).scalar_one()

    # 4. Validate
    validated = await validate_invite_for(db_session, invite.id)
    assert validated.counts["validated"] == 1
    await db_session.refresh(invite)
    assert invite.status is InviteStatus.VALID

    server = await db_session.get(DiscordServer, invite.server_id)
    assert server is not None
    assert server.name == "Amazon FC Night Shift"
    assert server.member_count == 4821
    assert server.guild_id == "555666777"

    # 5. Classify
    classified = await classify_server_for(
        db_session, server.id, occupation.id, query.query, "United States", job_id
    )
    assert classified.ok is True
    await db_session.refresh(server)
    assert server.keyword_score > 0
    assert server.relevance_score > 0

    # The job's counters tracked the whole run.
    job = await db_session.get(DiscoveryJob, job_id)
    assert job is not None
    assert job.queries_processed == 1
    assert job.search_results == 1
    assert job.pages_crawled == 1
    assert job.invites_found == 1
    assert job.unique_servers == 1


async def test_classification_recovers_the_run_from_the_community_itself(
    db_session: AsyncSession, _mocked_world: None
) -> None:
    """Called the way the live pipeline calls it: with a server id and nothing else.

    Invite validation is what queues classification, and it knows an invite and
    no more — no occupation, no country, no query. Every classification the
    running system performed arrived that way, so the scorer had no occupation
    keywords to match, no occupation to link, and no country hint. The test
    above hid it by passing all four arguments the pipeline never passes.
    """
    occupation = await _occupation(db_session)
    started = await start_discovery_for(
        db_session,
        {
            "occupation_id": occupation.id,
            "country": "United States",
            "sources": ["search_engine"],
            "max_queries": 1,
            "min_relevance": 60,
        },
    )
    query = (await db_session.execute(select(SearchQuery).limit(1))).scalar_one()

    search = await run_query_for(db_session, query.id, started.ids[0])
    await fetch_page_for(db_session, search.ids[0])
    await extract_from_result_for(db_session, search.ids[0])
    invite = (await db_session.execute(select(DiscordInvite).limit(1))).scalar_one()
    await validate_invite_for(db_session, invite.id)

    # No occupation, no query, no country, no job — exactly what validation has.
    classified = await classify_server_for(db_session, invite.server_id)
    assert classified.ok is True

    server = await db_session.get(DiscordServer, invite.server_id)
    assert server is not None
    # The occupation's keywords were loaded, so the score is not the zero a
    # scorer produces when it has nothing to match against.
    assert server.keyword_score > 0

    link = (
        await db_session.execute(
            select(ServerOccupation).where(ServerOccupation.server_id == server.id)
        )
    ).scalar_one()
    assert link.occupation_id == occupation.id


async def test_a_job_completes_once_its_queries_are_processed(
    db_session: AsyncSession, _mocked_world: None
) -> None:
    occupation = await _occupation(db_session)
    started = await start_discovery_for(
        db_session,
        {"occupation_id": occupation.id, "sources": ["search_engine"], "max_queries": 1},
    )
    job_id = started.ids[0]
    query = (await db_session.execute(select(SearchQuery).limit(1))).scalar_one()

    await run_query_for(db_session, query.id, job_id)
    result = await finalise_jobs_for(db_session)

    assert result.counts["completed"] == 1
    job = await db_session.get(DiscoveryJob, job_id)
    assert job is not None
    assert job.status is JobStatus.COMPLETED
    assert job.completed_at is not None


async def test_a_job_stays_open_while_queries_remain(
    db_session: AsyncSession, _mocked_world: None
) -> None:
    occupation = await _occupation(db_session)
    started = await start_discovery_for(
        db_session,
        {"occupation_id": occupation.id, "sources": ["search_engine"], "max_queries": 3},
    )
    job_id = started.ids[0]
    query = (await db_session.execute(select(SearchQuery).limit(1))).scalar_one()

    await run_query_for(db_session, query.id, job_id)
    await finalise_jobs_for(db_session)

    job = await db_session.get(DiscoveryJob, job_id)
    assert job is not None
    assert job.status is JobStatus.RUNNING


# ---------------------------------------------------------------------------
# Counters
# ---------------------------------------------------------------------------


async def test_counters_are_incremented_atomically(db_session: AsyncSession) -> None:
    """Several workers report progress on one job at the same time; a
    read-modify-write would lose updates under exactly that concurrency."""
    job = DiscoveryJob()
    db_session.add(job)
    await db_session.flush()

    for _ in range(5):
        await bump(db_session, job.id, pages_crawled=1, invites_found=2)
    await db_session.flush()
    await db_session.refresh(job)

    assert job.pages_crawled == 5
    assert job.invites_found == 10


async def test_an_unknown_counter_is_ignored(db_session: AsyncSession) -> None:
    """A typo in a stage must not silently write to an unrelated column."""
    job = DiscoveryJob()
    db_session.add(job)
    await db_session.flush()

    await bump(db_session, job.id, not_a_counter=5, pages_crawled=1)
    await db_session.flush()
    await db_session.refresh(job)

    assert job.pages_crawled == 1


async def test_counters_are_a_no_op_without_a_job(db_session: AsyncSession) -> None:
    """A stage can run outside a job — revalidation, for instance."""
    await bump(db_session, None, pages_crawled=1)


# ---------------------------------------------------------------------------
# Stopping (use case UC-43)
# ---------------------------------------------------------------------------


async def test_stopping_keeps_what_was_discovered(
    db_session: AsyncSession, _mocked_world: None
) -> None:
    occupation = await _occupation(db_session)
    started = await start_discovery_for(
        db_session,
        {"occupation_id": occupation.id, "sources": ["search_engine"], "max_queries": 2},
    )
    job_id = started.ids[0]
    query = (await db_session.execute(select(SearchQuery).limit(1))).scalar_one()
    await run_query_for(db_session, query.id, job_id)

    stopped = await DiscoveryOrchestrator(db_session).stop(job_id)

    assert stopped.status is JobStatus.STOPPED
    assert stopped.completed_at is not None
    results = (
        await db_session.execute(select(func.count()).select_from(SearchResult))
    ).scalar_one()
    assert results == 1


async def test_stopping_a_finished_job_is_a_no_op(db_session: AsyncSession) -> None:
    job = DiscoveryJob(status=JobStatus.COMPLETED)
    db_session.add(job)
    await db_session.flush()

    result = await DiscoveryOrchestrator(db_session).stop(job.id)

    assert result.status is JobStatus.COMPLETED


# ---------------------------------------------------------------------------
# Stage handoff
# ---------------------------------------------------------------------------


async def test_a_page_is_fetched_once_across_crawl_and_extract(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _mocked_world: None
) -> None:
    """Extraction reads what the crawl stage parsed instead of re-fetching.

    Two requests to every site for one page is both wasted budget and worse
    etiquette than the sources deserve (docs/CONVENTIONS.md section 9).
    """
    from fakeredis import aioredis

    from sources.crawler import fetcher as fetcher_module
    from sources.crawler import robots as robots_module

    # One instance, not one per call: a fresh client per lookup would be a
    # fresh empty store, and the test would pass against a cache that never hit.
    redis = aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr("backend.core.redis.get_client", lambda: redis)

    page_fetches = 0

    def counting_handler(request: httpx.Request) -> httpx.Response:
        nonlocal page_fetches
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        page_fetches += 1
        return httpx.Response(200, text=LISTING_PAGE, headers={"content-type": "text/html"})

    def build_counting_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(counting_handler))

    monkeypatch.setattr(fetcher_module, "build_client", build_counting_client)
    monkeypatch.setattr(robots_module, "build_client", build_counting_client)

    occupation = await _occupation(db_session)
    started = await start_discovery_for(
        db_session,
        {
            "occupation_id": occupation.id,
            "sources": ["search_engine"],
            "max_queries": 1,
            "min_relevance": 60,
        },
    )
    query = (await db_session.execute(select(SearchQuery).limit(1))).scalar_one()
    search = await run_query_for(db_session, query.id, started.ids[0])
    result_id = search.ids[0]

    await fetch_page_for(db_session, result_id)
    assert page_fetches == 1

    extract = await extract_from_result_for(db_session, result_id)

    assert page_fetches == 1, "extraction re-fetched a page the crawl stage had"
    assert extract.counts["invites_found"] == 1


async def test_extraction_still_works_without_the_cache(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _mocked_world: None
) -> None:
    """A cache miss must fall back to fetching, not lose the page.

    Redis being unavailable should cost a request, never a result.
    """
    monkeypatch.setattr("sources.crawler.cache.cache_get", _missing)

    occupation = await _occupation(db_session)
    started = await start_discovery_for(
        db_session,
        {
            "occupation_id": occupation.id,
            "sources": ["search_engine"],
            "max_queries": 1,
            "min_relevance": 60,
        },
    )
    query = (await db_session.execute(select(SearchQuery).limit(1))).scalar_one()
    search = await run_query_for(db_session, query.id, started.ids[0])
    result_id = search.ids[0]

    await fetch_page_for(db_session, result_id)
    extract = await extract_from_result_for(db_session, result_id)

    assert extract.counts["invites_found"] == 1
    assert extract.counts["servers_created"] == 1


async def _missing(_name: str, _client: object | None = None) -> None:
    return None


# ---------------------------------------------------------------------------
# Throughput
# ---------------------------------------------------------------------------


async def test_extraction_reads_a_constant_number_of_times(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _mocked_world: None
) -> None:
    """The stage must not issue a query per invite on the page.

    A directory listing carries dozens, and the round trips were the cost of
    the stage rather than the work: three queries per invite, so 120 for a page
    of forty. Whatever the page holds, the reads are now a fixed two.
    """
    from sqlalchemy import event

    from sources.crawler import cache as page_cache
    from sources.crawler.parser import PageContent

    links = [f"https://discord.gg/many{index:04d}" for index in range(30)]
    page = PageContent(
        url="https://listing.test/many",
        title="A listing with many invites",
        text=" ".join(links),
        links=links,
        link_text=dict.fromkeys(links, "Join"),
    )

    async def cached(_url: str) -> PageContent:
        return page

    monkeypatch.setattr(page_cache, "load", cached)

    result = SearchResult(
        url="https://listing.test/many",
        source_type=SourceType.SEARCH_ENGINE,
        title="A listing with many invites",
    )
    db_session.add(result)
    await db_session.flush()

    selects = 0

    def count(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        nonlocal selects
        if statement.lstrip().upper().startswith("SELECT"):
            selects += 1

    engine = db_session.get_bind()
    sync_engine = getattr(engine, "sync_engine", engine)
    event.listen(sync_engine, "before_cursor_execute", count)
    try:
        outcome = await extract_from_result_for(db_session, result.id)
    finally:
        event.remove(sync_engine, "before_cursor_execute", count)

    assert outcome.counts["invites_new"] == 30
    # Two batch reads, plus at most the search result itself.
    assert selects <= 3, f"{selects} queries for 30 invites; it should be constant"
