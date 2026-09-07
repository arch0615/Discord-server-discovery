"""Server list, detail, and review endpoints (use cases UC-25 to UC-39)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import InviteStatus, ReviewStatus, SourceType
from backend.models.classification import ClassificationResult
from backend.models.discovery import SearchQuery
from backend.models.occupation import Occupation
from backend.models.server import (
    BlockedServer,
    DiscordInvite,
    DiscordServer,
    ServerOccupation,
    ServerReview,
    ServerSource,
)


async def _server(
    session: AsyncSession,
    *,
    name: str = "Warehouse Hub",
    relevance: float = 88.0,
    member_count: int | None = 4800,
    country: str | None = "United States",
    language: str | None = "English",
    invites: tuple[tuple[str, InviteStatus], ...] | None = None,
    sources: tuple[SourceType, ...] = (SourceType.REDDIT,),
    guild_id: str | None = None,
) -> DiscordServer:
    server = DiscordServer(
        name=name,
        guild_id=guild_id,
        relevance_score=relevance,
        keyword_score=max(0.0, relevance - 10),
        member_count=member_count,
        country=country,
        language=language,
    )
    session.add(server)
    await session.flush()

    # Invite codes are globally unique, so the default is derived from the row
    # rather than shared — otherwise a test creating two communities collides
    # with its own fixture.
    if invites is None:
        invites = ((f"code{server.id}", InviteStatus.VALID),)

    for code, invite_status in invites:
        session.add(
            DiscordInvite(
                server_id=server.id,
                invite_code=code,
                invite_url=f"https://discord.gg/{code}",
                status=invite_status,
            )
        )
    for index, source_type in enumerate(sources):
        session.add(
            ServerSource(
                server_id=server.id,
                source_type=source_type,
                source_url=f"https://example.test/{server.id}/{index}",
                source_title="A directory of worker communities",
            )
        )
    await session.flush()
    await session.refresh(server)
    return server


# ---------------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------------


async def test_listing_requires_a_session(api_client: AsyncClient) -> None:
    assert (await api_client.get("/api/servers")).status_code == 401


# ---------------------------------------------------------------------------
# Listing and filtering (use cases UC-25 to UC-32)
# ---------------------------------------------------------------------------


async def test_the_list_is_paginated_with_a_total(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    for index in range(7):
        await _server(db_session, name=f"Server {index}", relevance=90 - index)

    body = (await admin_client.get("/api/servers", params={"page_size": 3})).json()

    assert body["total"] == 7
    assert body["pages"] == 3
    assert len(body["items"]) == 3


async def test_results_are_ranked_by_relevance_by_default(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session, name="Weak", relevance=41)
    await _server(db_session, name="Strong", relevance=92)

    items = (await admin_client.get("/api/servers")).json()["items"]

    assert [row["name"] for row in items] == ["Strong", "Weak"]


async def test_minimum_relevance_filters_reads_without_deleting_anything(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """Everything discovered is stored so the history can be re-scored."""
    await _server(db_session, name="Strong", relevance=88)
    await _server(db_session, name="Weak", relevance=41)

    filtered = (await admin_client.get("/api/servers", params={"min_relevance": 75})).json()
    everything = (await admin_client.get("/api/servers")).json()

    assert filtered["total"] == 1
    assert everything["total"] == 2


async def test_minimum_members_excludes_unknown_counts(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """Null means "not publicly available", not zero (use case UC-31)."""
    await _server(db_session, name="Known", member_count=9000)
    await _server(db_session, name="Unknown size", member_count=None)

    body = (await admin_client.get("/api/servers", params={"min_members": 1000})).json()

    assert body["total"] == 1
    assert body["items"][0]["name"] == "Known"


async def test_a_null_member_count_is_returned_as_null(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session, name="Unknown size", member_count=None)

    row = (await admin_client.get("/api/servers")).json()["items"][0]

    assert row["member_count"] is None


async def test_search_matches_name_and_description(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session, name="Amazon FC Night Shift")
    await _server(db_session, name="Retail Crew")

    body = (await admin_client.get("/api/servers", params={"search": "amazon"})).json()

    assert body["total"] == 1


async def test_filters_compose(admin_client: AsyncClient, db_session: AsyncSession) -> None:
    """The combination an operator actually uses (use case UC-32)."""
    await _server(
        db_session,
        name="Match",
        relevance=88,
        member_count=5000,
        country="United States",
        invites=(("valid1", InviteStatus.VALID),),
    )
    await _server(
        db_session,
        name="Wrong country",
        relevance=88,
        member_count=5000,
        country="United Kingdom",
    )
    await _server(
        db_session,
        name="Expired invite",
        relevance=88,
        member_count=5000,
        country="United States",
        invites=(("gone1", InviteStatus.EXPIRED),),
    )

    body = (
        await admin_client.get(
            "/api/servers",
            params={
                "country": "United States",
                "min_relevance": 75,
                "min_members": 1000,
                "invite_status": "valid",
            },
        )
    ).json()

    assert [row["name"] for row in body["items"]] == ["Match"]


async def test_a_community_is_reachable_while_one_invite_works(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """Reporting it as expired would hide a live community (use case UC-63)."""
    await _server(
        db_session,
        name="Two invites",
        invites=(("gone1", InviteStatus.EXPIRED), ("live1", InviteStatus.VALID)),
    )

    row = (await admin_client.get("/api/servers")).json()["items"][0]

    assert row["invite_status"] == "valid"
    assert row["primary_invite_url"] == "https://discord.gg/live1"


async def test_sorting_by_members_puts_unknown_counts_last(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session, name="Unknown", member_count=None)
    await _server(db_session, name="Big", member_count=9000)
    await _server(db_session, name="Small", member_count=10)

    items = (
        await admin_client.get(
            "/api/servers", params={"sort": "member_count", "order": "desc"}
        )
    ).json()["items"]

    assert [row["name"] for row in items] == ["Big", "Small", "Unknown"]


async def test_an_unknown_sort_key_falls_back_rather_than_failing(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session, name="Low", relevance=40)
    await _server(db_session, name="High", relevance=95)

    items = (await admin_client.get("/api/servers", params={"sort": "; DROP TABLE x"})).json()[
        "items"
    ]

    assert [row["name"] for row in items] == ["High", "Low"]


async def test_discovered_after_filters_by_first_discovery(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """The daily review workflow (use case UC-88)."""
    old = await _server(db_session, name="Old")
    old.first_discovered_at = datetime.now(UTC) - timedelta(days=10)
    await _server(db_session, name="New")
    await db_session.flush()

    cutoff = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    body = (await admin_client.get("/api/servers", params={"discovered_after": cutoff})).json()

    assert [row["name"] for row in body["items"]] == ["New"]


async def test_the_relevance_band_is_supplied_so_the_ui_does_not_rederive_it(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session, relevance=92)

    row = (await admin_client.get("/api/servers")).json()["items"][0]

    assert row["relevance_band"] == "excellent"


# ---------------------------------------------------------------------------
# Detail (use case UC-33)
# ---------------------------------------------------------------------------


async def test_detail_includes_invites_and_sources(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    server = await _server(
        db_session,
        invites=(("one1", InviteStatus.VALID), ("two2", InviteStatus.EXPIRED)),
        sources=(SourceType.REDDIT, SourceType.SEARCH_ENGINE),
    )

    body = (await admin_client.get(f"/api/servers/{server.id}")).json()

    assert {invite["invite_code"] for invite in body["invites"]} == {"one1", "two2"}
    assert {source["source_type"] for source in body["sources"]} == {
        "reddit",
        "search_engine",
    }


async def test_detail_shows_the_latest_classification_reason(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    server = await _server(db_session)
    db_session.add_all(
        [
            ClassificationResult(
                server_id=server.id,
                keyword_score=40,
                relevance_score=40,
                reason="An earlier, weaker assessment.",
            ),
            ClassificationResult(
                server_id=server.id,
                keyword_score=80,
                relevance_score=88,
                reason="Names warehouse employees explicitly.",
            ),
        ]
    )
    await db_session.flush()

    body = (await admin_client.get(f"/api/servers/{server.id}")).json()

    assert body["classification_reason"] == "Names warehouse employees explicitly."


async def test_detail_reports_all_three_scoring_inputs(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    server = await _server(db_session, relevance=88)
    server.ai_relevance_score = 92
    server.ai_confidence = 0.9
    await db_session.flush()

    body = (await admin_client.get(f"/api/servers/{server.id}")).json()

    assert body["keyword_score"] == 78
    assert body["ai_relevance_score"] == 92
    assert body["ai_confidence"] == pytest.approx(0.9)
    assert body["relevance_score"] == 88


async def test_an_unknown_server_is_404(admin_client: AsyncClient) -> None:
    response = await admin_client.get("/api/servers/999999")

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


async def test_occupations_are_listed_on_a_community(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    occupation = Occupation(name="Warehouse Worker", category="Logistics")
    db_session.add(occupation)
    await db_session.flush()
    server = await _server(db_session)
    db_session.add(
        ServerOccupation(server_id=server.id, occupation_id=occupation.id, confidence=0.9)
    )
    await db_session.flush()

    row = (await admin_client.get("/api/servers")).json()["items"][0]

    assert row["occupations"] == ["Warehouse Worker"]


async def test_a_community_reports_the_search_that_found_it(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """Provenance, not a judgement.

    Only a minority of communities are ever judged relevant to an occupation,
    so ``occupations`` alone leaves most rows blank. Every discovered community
    was turned up by a search for something, and that is a fact worth stating.
    """
    occupation = Occupation(name="Warehouse Worker", category="Logistics")
    db_session.add(occupation)
    await db_session.flush()

    query = SearchQuery(
        occupation_id=occupation.id,
        query="warehouse workers discord",
        query_normalised="warehouse workers discord",
        source_type=SourceType.SEARCH_ENGINE,
    )
    db_session.add(query)
    await db_session.flush()

    server = await _server(db_session)
    db_session.add(
        ServerSource(
            server_id=server.id,
            query_id=query.id,
            source_type=SourceType.SEARCH_ENGINE,
            source_url="https://example.test/found-here",
        )
    )
    await db_session.flush()

    row = (await admin_client.get("/api/servers")).json()["items"][0]

    assert row["found_for"] == ["Warehouse Worker"]
    # Nothing vouched for it, so the judgement stays empty.
    assert row["occupations"] == []


async def test_the_search_that_found_it_is_not_repeated_per_source(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """A community found five times by one occupation's queries is found for
    one occupation, not five."""
    occupation = Occupation(name="Warehouse Worker", category="Logistics")
    db_session.add(occupation)
    await db_session.flush()
    server = await _server(db_session)

    for index in range(3):
        query = SearchQuery(
            occupation_id=occupation.id,
            query=f"warehouse discord {index}",
            query_normalised=f"warehouse discord {index}",
            source_type=SourceType.SEARCH_ENGINE,
        )
        db_session.add(query)
        await db_session.flush()
        db_session.add(
            ServerSource(
                server_id=server.id,
                query_id=query.id,
                source_type=SourceType.SEARCH_ENGINE,
                source_url=f"https://example.test/page-{index}",
            )
        )
    await db_session.flush()

    row = (await admin_client.get("/api/servers")).json()["items"][0]

    assert row["found_for"] == ["Warehouse Worker"]


# ---------------------------------------------------------------------------
# Join status — the operator's own progress
# ---------------------------------------------------------------------------


async def test_a_community_starts_with_nothing_done_about_it(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session)

    row = (await admin_client.get("/api/servers")).json()["items"][0]

    assert row["join_status"] == "none"


async def test_the_operator_records_joining_a_community(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    server = await _server(db_session)

    body = (
        await admin_client.patch(
            f"/api/servers/{server.id}", json={"join_status": "join"}
        )
    ).json()

    assert body["join_status"] == "join"
    row = (await admin_client.get("/api/servers")).json()["items"][0]
    assert row["join_status"] == "join"


async def test_join_status_can_be_set_without_a_verdict(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """The two are independent. Recording "I joined this" must not quietly
    file a relevance verdict the operator never made."""
    server = await _server(db_session)

    body = (
        await admin_client.patch(
            f"/api/servers/{server.id}", json={"join_status": "bad"}
        )
    ).json()

    assert body["join_status"] == "bad"
    assert body["review_status"] == "unreviewed"
    count = (
        await db_session.execute(
            select(func.count())
            .select_from(ServerReview)
            .where(ServerReview.server_id == server.id)
        )
    ).scalar_one()
    assert count == 0


async def test_a_verdict_still_works_without_a_join_status(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """The field was added to an endpoint that already had callers."""
    server = await _server(db_session)

    body = (
        await admin_client.patch(
            f"/api/servers/{server.id}", json={"review_status": "relevant"}
        )
    ).json()

    assert body["review_status"] == "relevant"
    assert body["join_status"] == "none"


async def test_an_edit_naming_nothing_is_refused(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    server = await _server(db_session)

    response = await admin_client.patch(f"/api/servers/{server.id}", json={})

    assert response.status_code == 422


async def test_an_unknown_join_status_is_refused(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    server = await _server(db_session)

    response = await admin_client.patch(
        f"/api/servers/{server.id}", json={"join_status": "maybe-later"}
    )

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# Review (use cases UC-37 to UC-39, UC-80)
# ---------------------------------------------------------------------------


async def test_a_verdict_is_recorded(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    server = await _server(db_session)

    body = (
        await admin_client.patch(
            f"/api/servers/{server.id}", json={"review_status": "relevant"}
        )
    ).json()

    assert body["review_status"] == "relevant"


async def test_verdicts_accumulate_as_history(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """A change of mind must be auditable (use case UC-80)."""
    server = await _server(db_session)

    await admin_client.patch(f"/api/servers/{server.id}", json={"review_status": "maybe"})
    await admin_client.patch(f"/api/servers/{server.id}", json={"review_status": "relevant"})

    count = (
        await db_session.execute(
            select(func.count())
            .select_from(ServerReview)
            .where(ServerReview.server_id == server.id)
        )
    ).scalar_one()
    assert count == 2


async def test_a_human_verdict_leaves_the_classifier_output_intact(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """The disagreement stays visible rather than being resolved silently."""
    server = await _server(db_session, relevance=20)
    server.ai_relevance_score = 5
    server.ai_confidence = 0.9
    await db_session.flush()

    await admin_client.patch(f"/api/servers/{server.id}", json={"review_status": "relevant"})
    await db_session.refresh(server)

    assert server.review_status is ReviewStatus.RELEVANT
    assert server.ai_relevance_score == 5
    assert server.relevance_score == 20


async def test_blocking_adds_a_durable_blocklist_entry(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """Keyed so the block survives rediscovery (use case UC-39)."""
    server = await _server(db_session, guild_id="123456789")

    await admin_client.patch(
        f"/api/servers/{server.id}",
        json={"review_status": "blocked", "note": "Gaming server, not workers."},
    )

    blocked = (await db_session.execute(select(BlockedServer))).scalars().all()
    assert len(blocked) == 1
    assert blocked[0].guild_id == "123456789"
    assert blocked[0].reason == "Gaming server, not workers."


async def test_blocking_twice_does_not_duplicate_the_entry(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    server = await _server(db_session, guild_id="123456789")

    await admin_client.patch(f"/api/servers/{server.id}", json={"review_status": "blocked"})
    await admin_client.patch(f"/api/servers/{server.id}", json={"review_status": "blocked"})

    count = (
        await db_session.execute(select(func.count()).select_from(BlockedServer))
    ).scalar_one()
    assert count == 1


async def test_reviewed_communities_can_be_filtered(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    reviewed = await _server(db_session, name="Reviewed")
    await _server(db_session, name="Untouched")
    await admin_client.patch(
        f"/api/servers/{reviewed.id}", json={"review_status": "irrelevant"}
    )

    body = (
        await admin_client.get("/api/servers", params={"review_status": "irrelevant"})
    ).json()

    assert [row["name"] for row in body["items"]] == ["Reviewed"]


async def test_several_communities_can_be_reviewed_at_once(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    first = await _server(db_session, name="One")
    second = await _server(db_session, name="Two")

    response = await admin_client.post(
        "/api/servers/bulk-review",
        json={"server_ids": [first.id, second.id], "review_status": "relevant"},
    )

    assert response.status_code == 200
    assert "2 servers" in response.json()["message"]


async def test_a_bulk_review_skips_rows_that_vanished(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """A row deleted between selection and submission is not worth failing the
    whole batch over."""
    server = await _server(db_session)

    response = await admin_client.post(
        "/api/servers/bulk-review",
        json={"server_ids": [server.id, 999_999], "review_status": "relevant"},
    )

    assert response.status_code == 200
    assert "1 server" in response.json()["message"]


async def test_a_bulk_review_is_capped(admin_client: AsyncClient) -> None:
    """One request must not be able to rewrite the whole table."""
    response = await admin_client.post(
        "/api/servers/bulk-review",
        json={"server_ids": list(range(1, 600)), "review_status": "relevant"},
    )

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# Revalidation (use case UC-35)
# ---------------------------------------------------------------------------


async def test_revalidation_returns_immediately(
    admin_client: AsyncClient, db_session: AsyncSession, no_enqueue: None
) -> None:
    """A validation can be deferred by a rate limit; holding an HTTP request
    open for that would be worse than reporting progress in the interface."""
    server = await _server(
        db_session, invites=(("one1", InviteStatus.VALID), ("two2", InviteStatus.EXPIRED))
    )

    response = await admin_client.post(f"/api/servers/{server.id}/revalidate")

    assert response.status_code == 202
    assert "2 invites" in response.json()["message"]


async def test_revalidating_a_community_with_no_invites_says_so(
    admin_client: AsyncClient, db_session: AsyncSession, no_enqueue: None
) -> None:
    server = await _server(db_session, invites=())

    response = await admin_client.post(f"/api/servers/{server.id}/revalidate")

    assert response.status_code == 202
    assert "no invites" in response.json()["message"].lower()
