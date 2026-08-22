"""Model and repository behaviour against a real PostgreSQL schema."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import InviteStatus, KeywordType, ReviewStatus, SourceType
from backend.models import (
    DiscordInvite,
    DiscordServer,
    Keyword,
    Occupation,
    ServerOccupation,
    ServerSource,
    User,
)
from backend.repositories import (
    KeywordRepository,
    OccupationRepository,
    ServerRepository,
    UserRepository,
)
from backend.schemas.server import ServerFilters


async def _occupation(session: AsyncSession, name: str = "Warehouse Worker") -> Occupation:
    occupation = Occupation(name=name, category="Logistics", active=True)
    session.add(occupation)
    await session.flush()
    return occupation


async def _server(
    session: AsyncSession,
    *,
    name: str = "Warehouse Hub",
    relevance: float = 88.0,
    member_count: int | None = 48231,
    country: str | None = "US",
    guild_id: str | None = None,
) -> DiscordServer:
    server = DiscordServer(
        name=name,
        guild_id=guild_id,
        relevance_score=relevance,
        keyword_score=max(0.0, relevance - 12),
        member_count=member_count,
        country=country,
        language="English",
    )
    session.add(server)
    await session.flush()
    return server


# ---------------------------------------------------------------------------
# Constraints that encode product rules
# ---------------------------------------------------------------------------


async def test_member_count_may_be_null_meaning_not_publicly_available(
    db_session: AsyncSession,
) -> None:
    server = await _server(db_session, member_count=None)

    assert server.member_count is None


async def test_negative_member_count_is_rejected_by_the_database(
    db_session: AsyncSession,
) -> None:
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(
                DiscordServer(
                    name="Bad", relevance_score=10, keyword_score=10, member_count=-1
                )
            )
            await db_session.flush()


@pytest.mark.parametrize("score", [-1.0, 101.0])
async def test_relevance_score_is_bounded_by_the_database(
    db_session: AsyncSession, score: float
) -> None:
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(DiscordServer(name="Bad", relevance_score=score, keyword_score=0))
            await db_session.flush()


async def test_guild_id_is_unique_so_one_community_has_one_row(
    db_session: AsyncSession,
) -> None:
    await _server(db_session, name="First", guild_id="123456789")

    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            await _server(db_session, name="Second", guild_id="123456789")


async def test_invite_code_is_globally_unique(db_session: AsyncSession) -> None:
    server = await _server(db_session)

    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add_all(
                [
                    DiscordInvite(
                        server_id=server.id,
                        invite_code="abc123",
                        invite_url="https://x/abc123",
                    ),
                    DiscordInvite(
                        server_id=server.id,
                        invite_code="abc123",
                        invite_url="https://y/abc123",
                    ),
                ]
            )
            await db_session.flush()


async def test_keyword_is_unique_per_occupation_and_type(
    db_session: AsyncSession,
) -> None:
    occupation = await _occupation(db_session)

    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add_all(
                [
                    Keyword(
                        occupation_id=occupation.id,
                        keyword="forklift",
                        keyword_type=KeywordType.RELATED,
                    ),
                    Keyword(
                        occupation_id=occupation.id,
                        keyword="forklift",
                        keyword_type=KeywordType.RELATED,
                    ),
                ]
            )
            await db_session.flush()


async def test_same_keyword_may_exist_under_a_different_type(
    db_session: AsyncSession,
) -> None:
    occupation = await _occupation(db_session)
    db_session.add_all(
        [
            Keyword(
                occupation_id=occupation.id,
                keyword="amazon",
                keyword_type=KeywordType.COMPANY,
            ),
            Keyword(
                occupation_id=occupation.id,
                keyword="amazon",
                keyword_type=KeywordType.RELATED,
            ),
        ]
    )

    await db_session.flush()  # must not raise


# ---------------------------------------------------------------------------
# Canonical server with several sources (use cases UC-19, UC-20)
# ---------------------------------------------------------------------------


async def test_one_community_keeps_every_discovery_source(
    db_session: AsyncSession,
) -> None:
    server = await _server(db_session)
    db_session.add_all(
        [
            ServerSource(
                server_id=server.id,
                source_type=SourceType.REDDIT,
                source_url="https://reddit.com/r/x/1",
            ),
            ServerSource(
                server_id=server.id,
                source_type=SourceType.SEARCH_ENGINE,
                source_url="https://example.com/list",
            ),
        ]
    )
    await db_session.flush()
    await db_session.refresh(server)

    assert len(server.sources) == 2
    assert {source.source_type for source in server.sources} == {
        SourceType.REDDIT,
        SourceType.SEARCH_ENGINE,
    }


async def test_a_server_may_hold_invites_in_different_states(
    db_session: AsyncSession,
) -> None:
    """A community stays reachable while one invite is valid (use case UC-63)."""
    server = await _server(db_session)
    db_session.add_all(
        [
            DiscordInvite(
                server_id=server.id,
                invite_code="expired1",
                invite_url="https://discord.gg/expired1",
                status=InviteStatus.EXPIRED,
            ),
            DiscordInvite(
                server_id=server.id,
                invite_code="valid1",
                invite_url="https://discord.gg/valid1",
                status=InviteStatus.VALID,
            ),
        ]
    )
    await db_session.flush()
    await db_session.refresh(server)

    assert {invite.status for invite in server.invites} == {
        InviteStatus.EXPIRED,
        InviteStatus.VALID,
    }


# ---------------------------------------------------------------------------
# Repository filtering
# ---------------------------------------------------------------------------


async def test_min_members_excludes_unknown_counts_rather_than_treating_them_as_zero(
    db_session: AsyncSession,
) -> None:
    await _server(db_session, name="Known", member_count=5000)
    await _server(db_session, name="Unknown", member_count=None)
    repo = ServerRepository(db_session)

    rows, total = await repo.search(ServerFilters(min_members=1000), page=1, page_size=50)

    assert total == 1
    assert [row.name for row in rows] == ["Known"]


async def test_min_relevance_filters_reads_without_affecting_storage(
    db_session: AsyncSession,
) -> None:
    await _server(db_session, name="Strong", relevance=88)
    await _server(db_session, name="Weak", relevance=41)
    repo = ServerRepository(db_session)

    filtered, filtered_total = await repo.search(
        ServerFilters(min_relevance=75), page=1, page_size=50
    )
    everything, stored_total = await repo.search(ServerFilters(), page=1, page_size=50)

    assert filtered_total == 1
    assert [row.name for row in filtered] == ["Strong"]
    # Both rows remain stored, so the history can be re-scored later.
    assert stored_total == 2
    assert len(everything) == 2


async def test_sorting_by_member_count_puts_unknown_counts_last(
    db_session: AsyncSession,
) -> None:
    await _server(db_session, name="Unknown", member_count=None)
    await _server(db_session, name="Big", member_count=9000)
    await _server(db_session, name="Small", member_count=10)
    repo = ServerRepository(db_session)

    rows, _ = await repo.search(
        ServerFilters(sort="member_count", order="desc"), page=1, page_size=50
    )

    assert [row.name for row in rows] == ["Big", "Small", "Unknown"]


async def test_search_matches_name_and_description(db_session: AsyncSession) -> None:
    await _server(db_session, name="Amazon FC Nights")
    await _server(db_session, name="Retail Crew")
    repo = ServerRepository(db_session)

    rows, total = await repo.search(ServerFilters(search="amazon"), page=1, page_size=50)

    assert total == 1
    assert rows[0].name == "Amazon FC Nights"


async def test_invite_status_filter_matches_any_invite(
    db_session: AsyncSession,
) -> None:
    server = await _server(db_session, name="Has valid")
    db_session.add(
        DiscordInvite(
            server_id=server.id,
            invite_code="v1",
            invite_url="https://discord.gg/v1",
            status=InviteStatus.VALID,
        )
    )
    other = await _server(db_session, name="Only expired")
    db_session.add(
        DiscordInvite(
            server_id=other.id,
            invite_code="e1",
            invite_url="https://discord.gg/e1",
            status=InviteStatus.EXPIRED,
        )
    )
    await db_session.flush()
    repo = ServerRepository(db_session)

    rows, total = await repo.search(
        ServerFilters(invite_status=InviteStatus.VALID), page=1, page_size=50
    )

    assert total == 1
    assert rows[0].name == "Has valid"


async def test_pagination_totals_describe_the_filtered_population(
    db_session: AsyncSession,
) -> None:
    for index in range(7):
        await _server(db_session, name=f"Server {index}", relevance=90 - index)
    repo = ServerRepository(db_session)

    page_one, total = await repo.search(ServerFilters(), page=1, page_size=3)
    page_three, _ = await repo.search(ServerFilters(), page=3, page_size=3)

    assert total == 7
    assert len(page_one) == 3
    assert len(page_three) == 1


async def test_unknown_sort_key_falls_back_to_relevance(
    db_session: AsyncSession,
) -> None:
    await _server(db_session, name="Low", relevance=40)
    await _server(db_session, name="High", relevance=95)
    repo = ServerRepository(db_session)

    rows, _ = await repo.search(
        ServerFilters(sort="; DROP TABLE discord_servers"), page=1, page_size=50
    )

    assert [row.name for row in rows] == ["High", "Low"]


# ---------------------------------------------------------------------------
# Deduplication lookups
# ---------------------------------------------------------------------------


async def test_lookup_by_guild_id(db_session: AsyncSession) -> None:
    await _server(db_session, name="Canonical", guild_id="987654321")
    repo = ServerRepository(db_session)

    found = await repo.get_by_guild_id("987654321")

    assert found is not None
    assert found.name == "Canonical"


async def test_lookup_by_invite_code_resolves_to_its_server(
    db_session: AsyncSession,
) -> None:
    server = await _server(db_session, name="By invite")
    db_session.add(
        DiscordInvite(server_id=server.id, invite_code="abc123", invite_url="https://x/abc123")
    )
    await db_session.flush()
    repo = ServerRepository(db_session)

    found = await repo.get_by_invite_code("abc123")

    assert found is not None
    assert found.name == "By invite"


# ---------------------------------------------------------------------------
# Other repositories
# ---------------------------------------------------------------------------


async def test_user_lookup_is_case_insensitive(db_session: AsyncSession) -> None:
    db_session.add(User(email="Admin@Example.com", password_hash="x"))
    await db_session.flush()
    repo = UserRepository(db_session)

    assert await repo.get_by_email("admin@example.com") is not None
    assert await repo.get_by_email("  ADMIN@EXAMPLE.COM  ") is not None


async def test_occupation_aggregates_count_keywords_and_servers(
    db_session: AsyncSession,
) -> None:
    occupation = await _occupation(db_session)
    db_session.add_all(
        [
            Keyword(occupation_id=occupation.id, keyword="forklift"),
            Keyword(occupation_id=occupation.id, keyword="picker"),
        ]
    )
    server = await _server(db_session, relevance=80)
    db_session.add(
        ServerOccupation(server_id=server.id, occupation_id=occupation.id, confidence=0.9)
    )
    await db_session.flush()
    repo = OccupationRepository(db_session)

    aggregates = await repo.aggregates()

    keyword_count, server_count, average = aggregates[occupation.id]
    assert keyword_count == 2
    assert server_count == 1
    assert average == pytest.approx(80.0)


async def test_existing_keyword_texts_support_bulk_dedupe(
    db_session: AsyncSession,
) -> None:
    occupation = await _occupation(db_session)
    db_session.add(
        Keyword(
            occupation_id=occupation.id,
            keyword="forklift",
            keyword_type=KeywordType.RELATED,
        )
    )
    await db_session.flush()
    repo = KeywordRepository(db_session)

    existing = await repo.existing_texts(occupation.id, KeywordType.RELATED)

    assert existing == {"forklift"}


async def test_review_status_defaults_to_unreviewed(db_session: AsyncSession) -> None:
    server = await _server(db_session)

    assert server.review_status is ReviewStatus.UNREVIEWED


async def test_discovered_after_filter_uses_first_discovery(
    db_session: AsyncSession,
) -> None:
    old = await _server(db_session, name="Old")
    old.first_discovered_at = datetime.now(UTC) - timedelta(days=10)
    await _server(db_session, name="New")
    await db_session.flush()
    repo = ServerRepository(db_session)

    rows, total = await repo.search(
        ServerFilters(discovered_after=datetime.now(UTC) - timedelta(days=1)),
        page=1,
        page_size=50,
    )

    assert total == 1
    assert rows[0].name == "New"
