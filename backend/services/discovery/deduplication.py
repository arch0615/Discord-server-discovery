"""Recognising when two records describe the same community.

Duplicates are the normal case, not the exception: the same community is
advertised on Reddit, listed in a directory, and linked from a forum, and each
of those is a separate discovery. Collapsing them is what turns a pile of links
into a usable dataset (use cases UC-19, UC-20).

The matching rules are ordered by how much they can be trusted:

1. **Guild ID** — Discord's own identifier. Authoritative.
2. **Invite code** — one invite belongs to one guild. Authoritative.
3. **Normalised invite URL** — the same fact as (2), reached differently.
4. **Name and metadata similarity** — *not* an identifier, and never merged
   automatically. A great many communities are called "Job Hub" or "Warehouse",
   and merging on resemblance destroys real records. These are recorded for a
   human to decide.

Because guild ID only becomes known once an invite resolves, deduplication runs
in two passes: a cheap invite-code check before validation, so a known invite is
not revalidated, and a canonical guild merge afterwards.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from difflib import SequenceMatcher
from enum import StrEnum

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.logging import get_logger
from backend.models.server import (
    DiscordInvite,
    DiscordServer,
    DuplicateCandidate,
    ServerOccupation,
)

logger = get_logger(__name__)

#: Similarity at or above which two names are worth a human's attention.
#: Deliberately high: a flood of weak suggestions is the same as no queue.
SIMILARITY_THRESHOLD = 0.86

#: Words that carry no identifying signal. "Warehouse Workers Discord Server"
#: and "Warehouse Workers Community" should not look alike merely because both
#: end in a generic noun.
_NOISE_WORDS = frozenset(
    {
        "discord",
        "server",
        "community",
        "official",
        "the",
        "and",
        "hub",
        "group",
        "chat",
        "lounge",
    }
)

_NON_ALNUM = re.compile(r"[^a-z0-9]+")


class MatchType(StrEnum):
    """How a duplicate was recognised, in descending order of confidence."""

    GUILD_ID = "guild_id"
    INVITE_CODE = "invite_code"
    INVITE_URL = "invite_url"
    NAME_SIMILARITY = "name_similarity"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class MatchResult:
    """The outcome of looking for an existing record."""

    match_type: MatchType
    server: DiscordServer | None = None
    similarity: float = 1.0
    detail: str | None = None

    @property
    def found(self) -> bool:
        return self.server is not None

    @property
    def is_authoritative(self) -> bool:
        """Whether this match may be merged without asking a human."""
        return self.match_type in {
            MatchType.GUILD_ID,
            MatchType.INVITE_CODE,
            MatchType.INVITE_URL,
        }


def normalise_name(name: str) -> str:
    """Reduce a community name to its identifying words.

    Case, punctuation, emoji, and generic nouns are stripped, so
    "🏭 Warehouse Workers — Official Discord Server" and "warehouse workers"
    compare as the same thing.
    """
    lowered = _NON_ALNUM.sub(" ", name.lower())
    words = [word for word in lowered.split() if word and word not in _NOISE_WORDS]
    return " ".join(words)


def name_similarity(left: str, right: str) -> float:
    """How alike two community names are, 0 to 1.

    Returns 0 when either name reduces to nothing — two servers called
    "Discord Server" are not evidence of anything.
    """
    left_key = normalise_name(left)
    right_key = normalise_name(right)

    if not left_key or not right_key:
        return 0.0
    if left_key == right_key:
        return 1.0

    return SequenceMatcher(None, left_key, right_key).ratio()


class DeduplicationService:
    """Finds and merges records describing the same community."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Matching
    # ------------------------------------------------------------------

    async def find_existing(
        self,
        *,
        guild_id: str | None = None,
        invite_codes: list[str] | None = None,
        name: str | None = None,
        exclude_id: int | None = None,
    ) -> MatchResult:
        """Look for a record already describing this community.

        Tries the identifiers first and only falls back to name similarity,
        which never merges on its own.
        """
        if guild_id:
            match = await self._by_guild_id(guild_id, exclude_id)
            if match.found:
                return match

        for code in invite_codes or []:
            match = await self._by_invite_code(code, exclude_id)
            if match.found:
                return match

        if name:
            match = await self._by_name(name, exclude_id)
            if match.found:
                return match

        return MatchResult(match_type=MatchType.NONE)

    async def _by_guild_id(self, guild_id: str, exclude_id: int | None) -> MatchResult:
        statement = select(DiscordServer).where(
            DiscordServer.guild_id == guild_id,
            DiscordServer.merged_into_id.is_(None),
        )
        if exclude_id is not None:
            statement = statement.where(DiscordServer.id != exclude_id)

        server = (await self.session.execute(statement)).scalars().first()
        return MatchResult(
            match_type=MatchType.GUILD_ID if server else MatchType.NONE,
            server=server,
            detail=f"Same Discord guild ID {guild_id}" if server else None,
        )

    async def _by_invite_code(self, code: str, exclude_id: int | None) -> MatchResult:
        statement = (
            select(DiscordServer)
            .join(DiscordInvite, DiscordInvite.server_id == DiscordServer.id)
            .where(
                DiscordInvite.invite_code == code,
                DiscordServer.merged_into_id.is_(None),
            )
        )
        if exclude_id is not None:
            statement = statement.where(DiscordServer.id != exclude_id)

        server = (await self.session.execute(statement)).scalars().first()
        return MatchResult(
            match_type=MatchType.INVITE_CODE if server else MatchType.NONE,
            server=server,
            detail=f"Shares invite code {code}" if server else None,
        )

    async def _by_name(self, name: str, exclude_id: int | None) -> MatchResult:
        """Find the closest name match above the threshold.

        Candidates are narrowed in SQL by a shared leading word before the
        expensive comparison runs, so this does not degrade into comparing
        every new record against the entire table.
        """
        key = normalise_name(name)
        if not key:
            return MatchResult(match_type=MatchType.NONE)

        first_word = key.split()[0]
        if len(first_word) < 3:
            # Too short to narrow usefully; a one or two letter prefix matches
            # thousands of rows and the scan costs more than it saves.
            return MatchResult(match_type=MatchType.NONE)

        statement = select(DiscordServer).where(
            DiscordServer.merged_into_id.is_(None),
            or_(
                DiscordServer.name.ilike(f"%{first_word}%"),
                DiscordServer.name.ilike(f"{name[:20]}%"),
            ),
        )
        if exclude_id is not None:
            statement = statement.where(DiscordServer.id != exclude_id)

        candidates = (await self.session.execute(statement.limit(50))).scalars().all()

        best: DiscordServer | None = None
        best_score = 0.0
        for candidate in candidates:
            score = name_similarity(name, candidate.name)
            if score > best_score:
                best, best_score = candidate, score

        if best is None or best_score < SIMILARITY_THRESHOLD:
            return MatchResult(match_type=MatchType.NONE)

        return MatchResult(
            match_type=MatchType.NAME_SIMILARITY,
            server=best,
            similarity=best_score,
            detail=f"Name is {best_score:.0%} similar to {best.name!r}",
        )

    # ------------------------------------------------------------------
    # Acting on a match
    # ------------------------------------------------------------------

    async def flag_candidate(
        self, server: DiscordServer, match: MatchResult
    ) -> DuplicateCandidate | None:
        """Record a possible duplicate for a human to decide.

        Used for name similarity, which is never merged automatically. Returns
        None when the pair is already recorded, so re-running discovery does not
        fill the review queue with the same suggestion.
        """
        if match.server is None or match.server.id == server.id:
            return None

        low, high = sorted((server.id, match.server.id))
        existing = (
            (
                await self.session.execute(
                    select(DuplicateCandidate).where(
                        DuplicateCandidate.server_id == low,
                        DuplicateCandidate.candidate_id == high,
                    )
                )
            )
            .scalars()
            .first()
        )
        if existing is not None:
            return None

        candidate = DuplicateCandidate(
            server_id=low,
            candidate_id=high,
            similarity=match.similarity,
            reason=match.detail or "Possible duplicate",
            status="pending",
        )
        self.session.add(candidate)
        await self.session.flush()

        logger.info(
            "Flagged a possible duplicate for review",
            extra={
                "server_id": low,
                "candidate_id": high,
                "similarity": round(match.similarity, 3),
            },
        )
        return candidate

    async def merge(self, source: DiscordServer, target: DiscordServer) -> DiscordServer:
        """Fold ``source`` into ``target``.

        Everything that was discovered about the source is moved rather than
        dropped: its invites, its sources, and its occupation links all belong
        to the same community. The source row is kept and marked as merged,
        so the merge can be undone and its discovery history survives
        (docs/CONVENTIONS.md section 8).
        """
        if source.id == target.id:
            return target

        moved_invites = 0
        for invite in list(source.invites):
            invite.server_id = target.id
            moved_invites += 1

        moved_sources = 0
        existing_urls = {entry.source_url for entry in target.sources}
        for entry in list(source.sources):
            if entry.source_url in existing_urls:
                # The same page found both records; one row is enough.
                await self.session.delete(entry)
                continue
            entry.server_id = target.id
            existing_urls.add(entry.source_url)
            moved_sources += 1

        # Occupation links are keyed by (server_id, occupation_id), so they
        # cannot simply be repointed the way invites can — a link the target
        # already has would collide. The source's links are read, deleted, and
        # only the genuinely new ones recreated against the target.
        target_occupations = set(
            (
                await self.session.execute(
                    select(ServerOccupation.occupation_id).where(
                        ServerOccupation.server_id == target.id
                    )
                )
            )
            .scalars()
            .all()
        )
        source_links = (
            (
                await self.session.execute(
                    select(ServerOccupation).where(ServerOccupation.server_id == source.id)
                )
            )
            .scalars()
            .all()
        )

        to_create = [
            (link.occupation_id, link.confidence, link.assigned_by)
            for link in source_links
            if link.occupation_id not in target_occupations
        ]
        for link in source_links:
            await self.session.delete(link)
        # Deletes are flushed before the inserts so a repointed link cannot
        # collide with the row it is replacing.
        await self.session.flush()

        for occupation_id, confidence, assigned_by in to_create:
            self.session.add(
                ServerOccupation(
                    server_id=target.id,
                    occupation_id=occupation_id,
                    confidence=confidence,
                    assigned_by=assigned_by,
                )
            )

        # Keep whichever record knows more. A record discovered later may carry
        # metadata the earlier one never had.
        if target.guild_id is None and source.guild_id is not None:
            # The guild identity moves to the target, so the source must give
            # it up first — the column is unique, and two rows claiming one
            # guild is exactly the state deduplication exists to prevent.
            transferred = source.guild_id
            source.guild_id = None
            await self.session.flush()
            target.guild_id = transferred
        if target.description is None and source.description:
            target.description = source.description
        if target.icon_url is None and source.icon_url:
            target.icon_url = source.icon_url
        if target.member_count is None and source.member_count is not None:
            target.member_count = source.member_count
        if target.online_count is None and source.online_count is not None:
            target.online_count = source.online_count
        if target.country is None and source.country:
            target.country = source.country
            target.country_confidence = source.country_confidence
        if target.language is None and source.language:
            target.language = source.language
            target.language_confidence = source.language_confidence

        # The earliest discovery is when this community was actually first seen.
        target.first_discovered_at = min(
            target.first_discovered_at, source.first_discovered_at
        )
        target.last_seen_at = max(target.last_seen_at, source.last_seen_at)

        source.merged_into_id = target.id
        await self.session.flush()

        logger.info(
            "Merged duplicate community records",
            extra={
                "source_id": source.id,
                "target_id": target.id,
                "invites_moved": moved_invites,
                "sources_moved": moved_sources,
            },
        )
        return target

    async def unmerge(self, source: DiscordServer) -> DiscordServer:
        """Reverse a merge.

        Only the merge marker is cleared; the moved invites and sources stay
        with the target. A merge is destructive by nature, so this restores the
        record's independence rather than pretending it can restore its
        contents — which is exactly why merging is limited to authoritative
        identifiers.
        """
        source.merged_into_id = None
        await self.session.flush()
        logger.info("Unmerged a community record", extra={"server_id": source.id})
        return source

    async def resolve_candidate(
        self,
        candidate: DuplicateCandidate,
        *,
        merge: bool,
        user_id: int | None = None,
    ) -> None:
        """Record a human decision about a flagged pair."""
        candidate.status = "merged" if merge else "rejected"
        candidate.reviewed_by_user_id = user_id
        candidate.reviewed_at = datetime.now(UTC)

        if merge:
            source = await self.session.get(DiscordServer, candidate.candidate_id)
            target = await self.session.get(DiscordServer, candidate.server_id)
            if source is not None and target is not None:
                await self.merge(source, target)

        await self.session.flush()
