"""Deduplication (use cases UC-19, UC-20, UC-64, UC-65).

Duplicates are the normal case: the same community is advertised on Reddit,
listed in a directory, and linked from a forum. What matters is that
authoritative identifiers merge, resemblance does not, and merging never loses
what was discovered.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import InviteStatus, SourceType
from backend.models.occupation import Occupation
from backend.models.server import (
    DiscordInvite,
    DiscordServer,
    DuplicateCandidate,
    ServerOccupation,
    ServerSource,
)
from backend.services.discovery.deduplication import (
    SIMILARITY_THRESHOLD,
    DeduplicationService,
    MatchType,
    name_similarity,
    normalise_name,
)


async def _server(
    session: AsyncSession,
    *,
    name: str,
    guild_id: str | None = None,
    invite_codes: tuple[str, ...] = (),
    sources: tuple[str, ...] = (),
    **fields: object,
) -> DiscordServer:
    server = DiscordServer(
        name=name,
        guild_id=guild_id,
        relevance_score=fields.pop("relevance_score", 70),  # type: ignore[arg-type]
        keyword_score=60,
        **fields,
    )
    session.add(server)
    await session.flush()

    for code in invite_codes:
        session.add(
            DiscordInvite(
                server_id=server.id,
                invite_code=code,
                invite_url=f"https://discord.gg/{code}",
                status=InviteStatus.VALID,
            )
        )
    for url in sources:
        session.add(
            ServerSource(server_id=server.id, source_type=SourceType.REDDIT, source_url=url)
        )
    await session.flush()
    await session.refresh(server)
    return server


# ---------------------------------------------------------------------------
# Name normalisation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Warehouse Workers", "warehouse workers"),
        ("🏭 Warehouse Workers — Official Discord Server", "warehouse workers"),
        ("WAREHOUSE   workers!!!", "warehouse workers"),
        ("The Warehouse Workers Community", "warehouse workers"),
    ],
)
def test_names_reduce_to_their_identifying_words(raw: str, expected: str) -> None:
    assert normalise_name(raw) == expected


def test_generic_names_carry_no_signal() -> None:
    """Two servers called "Discord Server" are not evidence of anything."""
    assert name_similarity("Discord Server", "Discord Community") == 0.0


def test_identical_names_score_one() -> None:
    assert name_similarity("Warehouse Hub", "warehouse hub") == 1.0


def test_unrelated_names_score_low() -> None:
    assert name_similarity("Warehouse Workers", "Anime Fan Club") < 0.5


# ---------------------------------------------------------------------------
# Authoritative matching
# ---------------------------------------------------------------------------


async def test_guild_id_is_the_strongest_match(db_session: AsyncSession) -> None:
    await _server(db_session, name="Warehouse Hub", guild_id="123456789")
    service = DeduplicationService(db_session)

    match = await service.find_existing(guild_id="123456789")

    assert match.match_type is MatchType.GUILD_ID
    assert match.is_authoritative is True


async def test_invite_code_matches_the_same_community(db_session: AsyncSession) -> None:
    await _server(db_session, name="Warehouse Hub", invite_codes=("abc123",))
    service = DeduplicationService(db_session)

    match = await service.find_existing(invite_codes=["abc123"])

    assert match.match_type is MatchType.INVITE_CODE
    assert match.is_authoritative is True


async def test_the_same_community_under_two_invite_forms_is_one_record(
    db_session: AsyncSession,
) -> None:
    """discord.gg/abc123 and discord.com/invite/abc123 are the same thing."""
    await _server(db_session, name="Warehouse Hub", invite_codes=("abc123",))
    service = DeduplicationService(db_session)

    from sources.discord.invites import parse_invite_code

    code = parse_invite_code("https://discord.com/invite/abc123")
    match = await service.find_existing(invite_codes=[code or ""])

    assert match.found is True


async def test_no_match_yields_nothing(db_session: AsyncSession) -> None:
    await _server(db_session, name="Warehouse Hub", guild_id="111")
    service = DeduplicationService(db_session)

    match = await service.find_existing(guild_id="999", invite_codes=["nope"])

    assert match.match_type is MatchType.NONE
    assert match.found is False


async def test_an_already_merged_record_is_not_matched_against(
    db_session: AsyncSession,
) -> None:
    """A merged record must not keep absorbing new discoveries."""
    target = await _server(db_session, name="Canonical", guild_id="111")
    merged = await _server(db_session, name="Old", guild_id="222")
    merged.merged_into_id = target.id
    await db_session.flush()
    service = DeduplicationService(db_session)

    match = await service.find_existing(guild_id="222")

    assert match.found is False


# ---------------------------------------------------------------------------
# Name similarity is never merged automatically
# ---------------------------------------------------------------------------


async def test_a_similar_name_is_matched_but_not_authoritative(
    db_session: AsyncSession,
) -> None:
    """Merging on resemblance destroys real records."""
    await _server(db_session, name="Warehouse Workers Hub")
    service = DeduplicationService(db_session)

    match = await service.find_existing(name="Warehouse Workers Hub!")

    assert match.match_type is MatchType.NAME_SIMILARITY
    assert match.is_authoritative is False
    assert match.similarity >= SIMILARITY_THRESHOLD


async def test_a_similar_name_is_queued_for_a_human(db_session: AsyncSession) -> None:
    existing = await _server(db_session, name="Warehouse Workers Hub")
    new = await _server(db_session, name="Warehouse Workers Hub!")
    service = DeduplicationService(db_session)
    match = await service.find_existing(name=new.name, exclude_id=new.id)

    candidate = await service.flag_candidate(new, match)

    assert candidate is not None
    assert candidate.status == "pending"
    assert {candidate.server_id, candidate.candidate_id} == {existing.id, new.id}


async def test_the_same_pair_is_not_queued_twice(db_session: AsyncSession) -> None:
    """Re-running discovery must not fill the queue with one suggestion."""
    await _server(db_session, name="Warehouse Workers Hub")
    new = await _server(db_session, name="Warehouse Workers Hub!")
    service = DeduplicationService(db_session)
    match = await service.find_existing(name=new.name, exclude_id=new.id)

    first = await service.flag_candidate(new, match)
    second = await service.flag_candidate(new, match)

    assert first is not None
    assert second is None


async def test_generic_names_do_not_produce_candidates(
    db_session: AsyncSession,
) -> None:
    """A great many communities are called "Job Hub"."""
    await _server(db_session, name="Discord Server")
    service = DeduplicationService(db_session)

    match = await service.find_existing(name="Discord Community")

    assert match.found is False


# ---------------------------------------------------------------------------
# Merging preserves what was discovered
# ---------------------------------------------------------------------------


async def test_merging_moves_invites_and_sources(db_session: AsyncSession) -> None:
    target = await _server(
        db_session,
        name="Warehouse Hub",
        guild_id="111",
        invite_codes=("keep1",),
        sources=("https://reddit.com/a",),
    )
    source = await _server(
        db_session,
        name="Warehouse Hub Duplicate",
        invite_codes=("extra2",),
        sources=("https://forum.test/b",),
    )
    service = DeduplicationService(db_session)

    await service.merge(source, target)
    await db_session.refresh(target)

    assert {invite.invite_code for invite in target.invites} == {"keep1", "extra2"}
    assert {entry.source_url for entry in target.sources} == {
        "https://reddit.com/a",
        "https://forum.test/b",
    }


async def test_a_merged_record_is_kept_so_the_merge_can_be_undone(
    db_session: AsyncSession,
) -> None:
    target = await _server(db_session, name="Canonical", guild_id="111")
    source = await _server(db_session, name="Duplicate")
    service = DeduplicationService(db_session)

    await service.merge(source, target)

    assert source.merged_into_id == target.id
    # The row survives; merging is destructive and a wrong merge must be
    # reversible.
    assert await db_session.get(DiscordServer, source.id) is not None


async def test_unmerging_restores_independence(db_session: AsyncSession) -> None:
    target = await _server(db_session, name="Canonical", guild_id="111")
    source = await _server(db_session, name="Duplicate")
    service = DeduplicationService(db_session)
    await service.merge(source, target)

    await service.unmerge(source)

    assert source.merged_into_id is None


async def test_merging_keeps_whichever_record_knows_more(
    db_session: AsyncSession,
) -> None:
    """A record discovered later may carry metadata the earlier one lacked."""
    target = await _server(db_session, name="Canonical", guild_id=None)
    source = await _server(
        db_session,
        name="Duplicate",
        guild_id="999",
        description="A community for warehouse staff.",
        member_count=4800,
        country="US",
    )
    service = DeduplicationService(db_session)

    await service.merge(source, target)

    assert target.guild_id == "999"
    assert target.description == "A community for warehouse staff."
    assert target.member_count == 4800
    assert target.country == "US"


async def test_merging_does_not_overwrite_what_the_target_already_knows(
    db_session: AsyncSession,
) -> None:
    target = await _server(db_session, name="Canonical", member_count=9000, country="GB")
    source = await _server(db_session, name="Duplicate", member_count=10, country="US")
    service = DeduplicationService(db_session)

    await service.merge(source, target)

    assert target.member_count == 9000
    assert target.country == "GB"


async def test_the_earliest_discovery_date_survives(db_session: AsyncSession) -> None:
    """First seen means first seen, whichever record recorded it."""
    from datetime import UTC, datetime, timedelta

    old = datetime.now(UTC) - timedelta(days=90)
    target = await _server(db_session, name="Canonical")
    source = await _server(db_session, name="Duplicate")
    source.first_discovered_at = old
    await db_session.flush()
    service = DeduplicationService(db_session)

    await service.merge(source, target)

    assert target.first_discovered_at == old


async def test_duplicate_sources_are_collapsed_on_merge(
    db_session: AsyncSession,
) -> None:
    """The same page found both records; one row is enough."""
    target = await _server(db_session, name="Canonical", sources=("https://reddit.com/same",))
    source = await _server(db_session, name="Duplicate", sources=("https://reddit.com/same",))
    service = DeduplicationService(db_session)

    await service.merge(source, target)
    await db_session.refresh(target)

    assert len(target.sources) == 1


async def test_occupation_links_are_carried_over_without_duplicating(
    db_session: AsyncSession,
) -> None:
    occupation = Occupation(name="Warehouse Worker", category="Logistics")
    other = Occupation(name="Material Handler", category="Logistics")
    db_session.add_all([occupation, other])
    await db_session.flush()

    target = await _server(db_session, name="Canonical")
    source = await _server(db_session, name="Duplicate")
    db_session.add_all(
        [
            ServerOccupation(server_id=target.id, occupation_id=occupation.id, confidence=0.9),
            ServerOccupation(server_id=source.id, occupation_id=occupation.id, confidence=0.7),
            ServerOccupation(server_id=source.id, occupation_id=other.id, confidence=0.8),
        ]
    )
    await db_session.flush()
    service = DeduplicationService(db_session)

    await service.merge(source, target)
    await db_session.refresh(target)

    assert {link.occupation_id for link in target.occupation_links} == {
        occupation.id,
        other.id,
    }


async def test_merging_a_record_into_itself_is_a_no_op(
    db_session: AsyncSession,
) -> None:
    server = await _server(db_session, name="Only one")
    service = DeduplicationService(db_session)

    result = await service.merge(server, server)

    assert result is server
    assert server.merged_into_id is None


# ---------------------------------------------------------------------------
# Human decisions
# ---------------------------------------------------------------------------


async def test_rejecting_a_candidate_leaves_both_records_alone(
    db_session: AsyncSession,
) -> None:
    first = await _server(db_session, name="Warehouse Workers Hub")
    second = await _server(db_session, name="Warehouse Workers Hub!")
    service = DeduplicationService(db_session)
    match = await service.find_existing(name=second.name, exclude_id=second.id)
    candidate = await service.flag_candidate(second, match)
    assert candidate is not None

    await service.resolve_candidate(candidate, merge=False)

    assert candidate.status == "rejected"
    assert first.merged_into_id is None
    assert second.merged_into_id is None


async def test_accepting_a_candidate_performs_the_merge(
    db_session: AsyncSession,
) -> None:
    await _server(db_session, name="Warehouse Workers Hub")
    second = await _server(db_session, name="Warehouse Workers Hub!")
    service = DeduplicationService(db_session)
    match = await service.find_existing(name=second.name, exclude_id=second.id)
    candidate = await service.flag_candidate(second, match)
    assert candidate is not None

    await service.resolve_candidate(candidate, merge=True)

    assert candidate.status == "merged"
    merged = (
        await db_session.execute(
            select(DuplicateCandidate).where(DuplicateCandidate.id == candidate.id)
        )
    ).scalar_one()
    assert merged.reviewed_at is not None
