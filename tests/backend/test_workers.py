"""Pipeline tasks.

Tasks are acknowledged after completion, so a worker killed mid-task returns
the task to the queue and it runs again. Every task must therefore be safe to
run twice, and that is what most of these tests check.

Run in Celery's eager mode: task logic and routing are covered, the broker round
trip is not.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import InviteStatus, SourceType
from backend.models.discovery import DiscoveryJob, SearchQuery, SearchResult
from backend.models.logs import CrawlerLog
from backend.models.occupation import Occupation
from backend.models.server import DiscordInvite, DiscordServer, ServerSource
from workers.queues import TASK_ROUTES, queue_names

PAGE_HTML = """
<html><head><title>Best Discord servers for warehouse workers</title></head>
<body>
  <p>Amazon fulfillment centre night shift crew hang out here.</p>
  <a href="https://discord.gg/warehouse1">Join the Discord</a>
  <a href="https://discord.com/invite/warehouse2">Second server</a>
</body></html>
"""

ROBOTS = "User-agent: *\nAllow: /\n"


@pytest.fixture(autouse=True)
def _session_for_tasks(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the task session scope at the test's rolled-back transaction."""
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _scope() -> Any:
        yield db_session

    monkeypatch.setattr("workers.base.session_scope", _scope)


@pytest.fixture
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Serve a fixed page for every fetch, so tasks never touch the network."""
    from sources.crawler import fetcher as fetcher_module
    from sources.crawler import robots as robots_module

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS)
        return httpx.Response(200, text=PAGE_HTML, headers={"content-type": "text/html"})

    def build(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(fetcher_module, "build_client", build)
    monkeypatch.setattr(robots_module, "build_client", build)


async def _search_result(
    session: AsyncSession, url: str = "https://example.test/list"
) -> SearchResult:
    job = DiscoveryJob()
    session.add(job)
    await session.flush()

    # Reuse the occupation when one already exists: the name is unique, and a
    # test that calls this twice should not trip over its own fixture.
    occupation = (
        (
            await session.execute(
                select(Occupation).where(Occupation.name == "Warehouse Worker")
            )
        )
        .scalars()
        .first()
    )
    if occupation is None:
        occupation = Occupation(name="Warehouse Worker", category="Logistics")
        session.add(occupation)
        await session.flush()

    query = SearchQuery(
        occupation_id=occupation.id,
        query=f'"warehouse worker" discord {url}',
        query_normalised=f'"warehouse worker" discord {url}',
        source_type=SourceType.SEARCH_ENGINE,
    )
    session.add(query)
    await session.flush()

    result = SearchResult(
        job_id=job.id,
        query_id=query.id,
        source_type=SourceType.SEARCH_ENGINE,
        title="Warehouse worker communities",
        url=url,
        snippet="A list of Discord servers for warehouse staff.",
    )
    session.add(result)
    await session.flush()
    return result


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------


def test_every_task_routes_to_a_real_queue(celery_eager: Any) -> None:
    """A typo would silently route tasks to a queue nobody consumes."""
    names = set(queue_names())

    registered = [name for name in celery_eager.tasks if name.startswith("workers.")]
    assert registered

    for task_name in registered:
        route = celery_eager.amqp.router.route({}, task_name)
        assert str(route["queue"]).split()[2] in names or any(
            task_name.startswith(pattern.rstrip("*")) for pattern in TASK_ROUTES
        )


# ---------------------------------------------------------------------------
# Extraction (use case UC-15)
# ---------------------------------------------------------------------------


async def test_invites_on_a_page_become_servers(
    db_session: AsyncSession, celery_eager: Any, _no_network: None
) -> None:
    from workers.discord.extract import extract_from_result_for

    result = await _search_result(db_session)

    outcome = (await extract_from_result_for(db_session, result.id)).to_dict()

    assert outcome["ok"] is True
    assert outcome["counts"]["invites_found"] == 2
    assert outcome["counts"]["invites_new"] == 2
    assert outcome["counts"]["servers_created"] == 2


async def test_extraction_running_twice_creates_nothing_extra(
    db_session: AsyncSession, celery_eager: Any, _no_network: None
) -> None:
    """A worker killed mid-task returns it to the queue; it will run again."""
    from workers.discord.extract import extract_from_result_for

    result = await _search_result(db_session)

    (await extract_from_result_for(db_session, result.id)).to_dict()
    second = (await extract_from_result_for(db_session, result.id)).to_dict()

    servers = (
        await db_session.execute(select(func.count()).select_from(DiscordServer))
    ).scalar_one()
    invites = (
        await db_session.execute(select(func.count()).select_from(DiscordInvite))
    ).scalar_one()

    assert servers == 2
    assert invites == 2
    assert second["counts"]["invites_known"] == 2


async def test_a_second_page_mentioning_a_known_invite_adds_a_source(
    db_session: AsyncSession, celery_eager: Any, _no_network: None
) -> None:
    """Every discovery is kept, which is what makes source effectiveness
    measurable (use case UC-20)."""
    from workers.discord.extract import extract_from_result_for

    first = await _search_result(db_session, "https://example.test/one")
    second = await _search_result(db_session, "https://example.test/two")

    await extract_from_result_for(db_session, first.id)
    await extract_from_result_for(db_session, second.id)

    sources = (
        await db_session.execute(select(func.count()).select_from(ServerSource))
    ).scalar_one()
    servers = (
        await db_session.execute(select(func.count()).select_from(DiscordServer))
    ).scalar_one()

    assert servers == 2
    assert sources == 4  # two communities, each found on two pages


async def test_a_missing_result_is_reported_not_raised(
    db_session: AsyncSession, celery_eager: Any
) -> None:
    from workers.discord.extract import extract_from_result_for

    outcome = (await extract_from_result_for(db_session, 999_999)).to_dict()

    assert outcome["ok"] is False
    assert outcome["error"] is not None


# ---------------------------------------------------------------------------
# Crawling (use case UC-14)
# ---------------------------------------------------------------------------


async def test_fetching_records_an_outcome_for_every_page(
    db_session: AsyncSession, celery_eager: Any, _no_network: None
) -> None:
    from workers.crawler.crawl import fetch_page_for

    result = await _search_result(db_session)

    outcome = (await fetch_page_for(db_session, result.id)).to_dict()

    assert outcome["counts"]["fetched"] == 1
    logs = (
        await db_session.execute(select(func.count()).select_from(CrawlerLog))
    ).scalar_one()
    assert logs == 1


async def test_a_page_is_not_fetched_twice(
    db_session: AsyncSession, celery_eager: Any, _no_network: None
) -> None:
    """The processed flag means a repeated task costs no request."""
    from workers.crawler.crawl import fetch_page_for

    result = await _search_result(db_session)

    (await fetch_page_for(db_session, result.id)).to_dict()
    second = (await fetch_page_for(db_session, result.id)).to_dict()

    assert second["counts"] == {"skipped": 1}


async def test_a_refused_page_is_recorded_rather_than_retried(
    db_session: AsyncSession,
    celery_eager: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """robots.txt refusing us is a fact about the page, not a task failure."""
    from sources.crawler import fetcher as fetcher_module
    from sources.crawler import robots as robots_module
    from workers.crawler.crawl import fetch_page_for

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /\n")
        return httpx.Response(200, text=PAGE_HTML)

    def build(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(fetcher_module, "build_client", build)
    monkeypatch.setattr(robots_module, "build_client", build)

    result = await _search_result(db_session)
    outcome = (await fetch_page_for(db_session, result.id)).to_dict()

    assert outcome["ok"] is True
    assert outcome["counts"]["fetched"] == 0

    log = (await db_session.execute(select(CrawlerLog).limit(1))).scalar_one()
    assert log.status == "robots_disallowed"


async def test_outcomes_can_be_summarised_for_a_job(
    db_session: AsyncSession, celery_eager: Any, _no_network: None
) -> None:
    """ "Zero communities found" and "every page was disallowed" look identical
    in a result count and are entirely different problems."""
    from workers.crawler.crawl import fetch_page_for, outcome_counts_for

    result = await _search_result(db_session)
    (await fetch_page_for(db_session, result.id)).to_dict()

    summary = (await outcome_counts_for(db_session, result.job_id)).to_dict()

    assert summary["counts"].get("ok") == 1


# ---------------------------------------------------------------------------
# Validation (use cases UC-17, UC-53)
# ---------------------------------------------------------------------------


async def _invite(session: AsyncSession, code: str = "abc123") -> DiscordInvite:
    server = DiscordServer(name="Unknown", keyword_score=0, relevance_score=0)
    session.add(server)
    await session.flush()
    invite = DiscordInvite(
        server_id=server.id,
        invite_code=code,
        invite_url=f"https://discord.gg/{code}",
        status=InviteStatus.UNKNOWN,
    )
    session.add(invite)
    await session.flush()
    return invite


def _discord_response(payload: dict[str, Any], status: int = 200) -> Any:
    def build(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(status, json=payload))
        )

    return build


async def test_a_valid_invite_records_public_metadata(
    db_session: AsyncSession, celery_eager: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sources.discord import validator as validator_module
    from workers.discord.validate import validate_invite_for

    monkeypatch.setattr(
        validator_module,
        "build_client",
        _discord_response(
            {
                "code": "abc123",
                "approximate_member_count": 4821,
                "approximate_presence_count": 310,
                "guild": {
                    "id": "111222333",
                    "name": "Amazon FC Night Shift",
                    "description": "For fulfilment centre staff.",
                    "icon": "abc",
                },
            }
        ),
    )

    invite = await _invite(db_session)
    outcome = (await validate_invite_for(db_session, invite.id)).to_dict()

    assert outcome["counts"]["validated"] == 1
    await db_session.refresh(invite)
    assert invite.status is InviteStatus.VALID
    server = await db_session.get(DiscordServer, invite.server_id)
    assert server is not None
    assert server.name == "Amazon FC Night Shift"
    assert server.member_count == 4821
    assert server.guild_id == "111222333"


async def test_two_invites_to_one_guild_are_merged_after_validation(
    db_session: AsyncSession, celery_eager: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Guild ID is only known once an invite resolves, which is why this is the
    second deduplication pass."""
    from sources.discord import validator as validator_module
    from workers.discord.validate import validate_invite_for

    payload = {
        "code": "x",
        "guild": {"id": "999", "name": "Warehouse Hub"},
    }
    monkeypatch.setattr(validator_module, "build_client", _discord_response(payload))

    first = await _invite(db_session, "code1")
    second = await _invite(db_session, "code2")

    await validate_invite_for(db_session, first.id)
    outcome = (await validate_invite_for(db_session, second.id)).to_dict()

    assert outcome["counts"]["merged"] == 1
    await db_session.refresh(second)
    merged_server = await db_session.get(DiscordServer, second.server_id)
    assert merged_server is not None


async def test_a_gone_invite_is_expired_not_deleted(
    db_session: AsyncSession, celery_eager: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The community record survives so its history is not lost (UC-62)."""
    from sources.discord import validator as validator_module
    from workers.discord.validate import validate_invite_for

    monkeypatch.setattr(
        validator_module,
        "build_client",
        _discord_response({"message": "Unknown Invite"}, status=404),
    )

    invite = await _invite(db_session)
    (await validate_invite_for(db_session, invite.id)).to_dict()

    await db_session.refresh(invite)
    assert invite.status is InviteStatus.EXPIRED
    assert await db_session.get(DiscordServer, invite.server_id) is not None


async def test_a_rate_limited_check_leaves_the_invite_alone(
    db_session: AsyncSession, celery_eager: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Giving it a status it did not earn would be worse than leaving it."""
    from sources.discord import validator as validator_module
    from workers.discord.validate import validate_invite_for

    monkeypatch.setattr(
        validator_module,
        "build_client",
        _discord_response({"retry_after": 60.0, "global": True}, status=429),
    )

    invite = await _invite(db_session)
    outcome = (await validate_invite_for(db_session, invite.id)).to_dict()

    assert outcome["counts"] == {"skipped": 1}
    await db_session.refresh(invite)
    assert invite.status is InviteStatus.UNKNOWN


async def test_only_due_invites_are_queued_for_revalidation(
    db_session: AsyncSession, celery_eager: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sources.discord import validator as validator_module
    from workers.discord.validate import revalidate_due_for

    monkeypatch.setattr(
        validator_module,
        "build_client",
        _discord_response({"message": "Unknown Invite"}, status=404),
    )

    from workers.discord import validate as validate_module

    monkeypatch.setattr(validate_module.validate_invite, "delay", lambda *a, **k: None)

    due = await _invite(db_session, "duenow")
    due.next_check_at = datetime.now(UTC) - timedelta(hours=1)
    later = await _invite(db_session, "duelater")
    later.next_check_at = datetime.now(UTC) + timedelta(days=7)
    await db_session.flush()

    outcome = (await revalidate_due_for(db_session, limit=50)).to_dict()

    assert outcome["counts"]["queued"] == 1
    assert due.id in outcome["ids"]
    assert later.id not in outcome["ids"]


async def test_a_revalidation_sweep_is_bounded(
    db_session: AsyncSession, celery_eager: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At ten thousand invites an unbounded sweep is a burst Discord notices."""
    from sources.discord import validator as validator_module
    from workers.discord.validate import revalidate_due_for

    monkeypatch.setattr(
        validator_module,
        "build_client",
        _discord_response({"message": "Unknown Invite"}, status=404),
    )

    from workers.discord import validate as validate_module

    monkeypatch.setattr(validate_module.validate_invite, "delay", lambda *a, **k: None)

    for index in range(6):
        invite = await _invite(db_session, f"batch{index}")
        invite.next_check_at = datetime.now(UTC) - timedelta(hours=1)
    await db_session.flush()

    outcome = (await revalidate_due_for(db_session, limit=3)).to_dict()

    assert outcome["counts"]["queued"] == 3


# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------


async def test_a_merged_record_is_not_deduplicated_again(
    db_session: AsyncSession, celery_eager: Any
) -> None:
    from workers.discovery.deduplicate import deduplicate_server_for

    target = DiscordServer(name="Canonical", guild_id="1", keyword_score=0, relevance_score=0)
    source = DiscordServer(name="Duplicate", keyword_score=0, relevance_score=0)
    db_session.add_all([target, source])
    await db_session.flush()
    source.merged_into_id = target.id
    await db_session.flush()

    outcome = (await deduplicate_server_for(db_session, source.id)).to_dict()

    assert outcome["counts"] == {"already_merged": 1}


async def test_a_similar_name_is_flagged_not_merged(
    db_session: AsyncSession, celery_eager: Any
) -> None:
    """A great many communities are called "Job Hub"."""
    from workers.discovery.deduplicate import deduplicate_server_for

    db_session.add(
        DiscordServer(name="Warehouse Workers Hub", keyword_score=0, relevance_score=0)
    )
    candidate = DiscordServer(
        name="Warehouse Workers Hub!", keyword_score=0, relevance_score=0
    )
    db_session.add(candidate)
    await db_session.flush()

    outcome = (await deduplicate_server_for(db_session, candidate.id)).to_dict()

    assert outcome["counts"].get("flagged") == 1
    await db_session.refresh(candidate)
    assert candidate.merged_into_id is None


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


async def test_a_merged_record_is_not_classified(
    db_session: AsyncSession, celery_eager: Any
) -> None:
    """Its records belong to another community; scores nobody reads."""
    from workers.classification.classify import classify_server_for

    target = DiscordServer(name="Canonical", keyword_score=0, relevance_score=0)
    source = DiscordServer(name="Duplicate", keyword_score=0, relevance_score=0)
    db_session.add_all([target, source])
    await db_session.flush()
    source.merged_into_id = target.id
    await db_session.flush()

    outcome = (await classify_server_for(db_session, source.id)).to_dict()

    assert outcome["counts"] == {"skipped_merged": 1}


async def test_classification_scores_a_community(
    db_session: AsyncSession, celery_eager: Any
) -> None:
    from workers.classification.classify import classify_server_for

    occupation = Occupation(name="Warehouse Worker", category="Logistics")
    db_session.add(occupation)
    await db_session.flush()

    server = DiscordServer(
        name="Amazon Warehouse Workers",
        description="Community for Amazon employees. Talk about shifts.",
        keyword_score=0,
        relevance_score=0,
    )
    db_session.add(server)
    await db_session.flush()

    outcome = (await classify_server_for(db_session, server.id, occupation.id)).to_dict()

    assert outcome["ok"] is True
    assert outcome["counts"]["keyword_score"] > 0
    await db_session.refresh(server)
    assert server.relevance_score > 0


async def test_a_robots_refusal_fits_in_the_log_column(
    db_session: AsyncSession, celery_eager: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The status column must hold every FetchOutcome value.

    "robots_unavailable" is eighteen characters, so a narrower column fails
    exactly when a site refuses us — the case most worth recording.
    """
    from sources.crawler import fetcher as fetcher_module
    from sources.crawler import robots as robots_module
    from sources.crawler.fetcher import FetchOutcome
    from workers.crawler.crawl import fetch_page_for

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(503)
        return httpx.Response(200, text=PAGE_HTML)

    def build(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(fetcher_module, "build_client", build)
    monkeypatch.setattr(robots_module, "build_client", build)

    result = await _search_result(db_session, "https://example.test/refused")
    await fetch_page_for(db_session, result.id)

    log = (
        await db_session.execute(select(CrawlerLog).where(CrawlerLog.url == result.url))
    ).scalar_one()
    assert log.status == FetchOutcome.ROBOTS_UNAVAILABLE.value
