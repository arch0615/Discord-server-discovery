"""Reading and reviewing discovered communities (use cases UC-25 to UC-39)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import InviteStatus, JoinStatus, ReviewStatus
from backend.core.errors import NotFoundError
from backend.core.logging import get_logger
from backend.models.discovery import SearchQuery
from backend.models.occupation import Occupation
from backend.models.server import (
    BlockedServer,
    DiscordServer,
    ServerReview,
    ServerSource,
)
from backend.repositories.server import ServerRepository
from backend.schemas.server import (
    DiscordInviteRead,
    DiscordServerDetailRead,
    DiscordServerRead,
    ServerFilters,
    ServerSourceRead,
)

logger = get_logger(__name__)

#: Strongest first. A community carrying both a human correction and a keyword
#: match is described by the human one.
_BASIS_ORDER = ("human", "ai", "keyword")


def _strongest_basis(server: DiscordServer) -> str | None:
    """What decided this community's occupations, at its most authoritative.

    Reported so the table can tell a match on words apart from a judgement
    something actually made. Without it a keyword hit on "waiter" in an esports
    server reads exactly like a model having considered the question.
    """
    bases = {link.assigned_by for link in server.occupation_links}
    return next((basis for basis in _BASIS_ORDER if basis in bases), None)


class ServerService:
    """Serves the server list, detail view, and operator review actions."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ServerRepository(session)

    # ------------------------------------------------------------------
    # Reading
    # ------------------------------------------------------------------

    def summary(
        self, server: DiscordServer, found_for: list[str] | None = None
    ) -> DiscordServerRead:
        """Flatten a community for the table.

        The invite status shown is the best any of its invites has: a community
        with one expired and one working invite is reachable, and showing it as
        expired would hide a live community (use case UC-63).
        """
        return DiscordServerRead(
            id=server.id,
            guild_id=server.guild_id,
            name=server.name,
            description=server.description,
            icon_url=server.icon_url,
            member_count=server.member_count,
            online_count=server.online_count,
            language=server.language,
            language_confidence=server.language_confidence,
            country=server.country,
            country_confidence=server.country_confidence,
            keyword_score=server.keyword_score,
            ai_relevance_score=server.ai_relevance_score,
            ai_confidence=server.ai_confidence,
            relevance_score=server.relevance_score,
            review_status=server.review_status,
            join_status=server.join_status,
            invite_status=_best_invite_status(server),
            primary_invite_url=_primary_invite_url(server),
            occupations=[
                link.occupation.name
                for link in server.occupation_links
                if link.occupation is not None
            ],
            occupations_assigned_by=_strongest_basis(server),
            found_for=found_for or [],
            industry=server.industry,
            primary_source=_primary_source(server),
            first_discovered_at=server.first_discovered_at,
            last_seen_at=server.last_seen_at,
            last_validated_at=server.last_validated_at,
        )

    async def search(
        self, filters: ServerFilters, *, page: int, page_size: int
    ) -> tuple[list[DiscordServerRead], int]:
        """One filtered, sorted page plus the total matching count."""
        rows, total = await self.repo.search(filters, page=page, page_size=page_size)
        found_for = await self._found_for([row.id for row in rows])
        return [self.summary(row, found_for.get(row.id)) for row in rows], total

    async def _found_for(self, server_ids: list[int]) -> dict[int, list[str]]:
        """The occupations whose searches turned each community up.

        Read from the query that found it rather than from the occupation
        links, because those record a judgement and this records a fact. Every
        discovered community has one, so this is what lets the column say
        something true about every row instead of only the minority a
        classifier has been able to vouch for.

        One statement for the whole page. Walking each row's sources instead
        would be fifty round trips to say the same thing.
        """
        if not server_ids:
            return {}

        rows = (
            await self.session.execute(
                select(ServerSource.server_id, Occupation.name)
                .join(SearchQuery, SearchQuery.id == ServerSource.query_id)
                .join(Occupation, Occupation.id == SearchQuery.occupation_id)
                .where(ServerSource.server_id.in_(server_ids))
                .distinct()
                .order_by(ServerSource.server_id, Occupation.name)
            )
        ).all()

        grouped: dict[int, list[str]] = {}
        for server_id, name in rows:
            grouped.setdefault(server_id, []).append(name)
        return grouped

    async def get(self, server_id: int) -> DiscordServer:
        server = await self.repo.get_detail(server_id)
        if server is None:
            raise NotFoundError(f"No server with id {server_id}.")
        return server

    async def detail(self, server_id: int) -> DiscordServerDetailRead:
        """Everything known about one community (use case UC-33)."""
        server = await self.get(server_id)
        summary = self.summary(server, (await self._found_for([server_id])).get(server_id))

        latest = await self._latest_classification_reason(server_id)

        return DiscordServerDetailRead(
            **summary.model_dump(exclude={"relevance_band"}),
            invites=[
                DiscordInviteRead.model_validate(invite)
                for invite in sorted(server.invites, key=lambda entry: entry.first_seen_at)
            ],
            sources=[
                ServerSourceRead.model_validate(source)
                for source in sorted(server.sources, key=lambda entry: entry.discovered_at)
            ],
            classification_reason=latest,
        )

    async def _latest_classification_reason(self, server_id: int) -> str | None:
        """The most recent explanation, shown on the detail page.

        History is preserved in full; only the newest is surfaced by default
        (use case UC-80).
        """
        from backend.models.classification import ClassificationResult

        return (
            await self.session.execute(
                select(ClassificationResult.reason)
                .where(ClassificationResult.server_id == server_id)
                .order_by(ClassificationResult.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    # ------------------------------------------------------------------
    # Review (use cases UC-37 to UC-39, UC-79, UC-80)
    # ------------------------------------------------------------------

    async def set_join_status(self, server_id: int, status: JoinStatus) -> DiscordServer:
        """Record what the operator has done about a community.

        Deliberately not part of ``review``: that appends an audit trail and
        can add a blocklist entry, neither of which belongs to "I joined this".
        This is a working marker the operator flips from the table while going
        through a list, and rewriting it is not a decision anyone needs the
        history of.
        """
        server = await self.get(server_id)
        server.join_status = status
        await self.session.flush()
        logger.info(
            "Set join status",
            extra={"server_id": server.id, "join_status": status.value},
        )
        return server

    async def review(
        self,
        server_id: int,
        status: ReviewStatus,
        *,
        user_id: int | None = None,
        note: str | None = None,
    ) -> DiscordServer:
        """Record an operator's verdict.

        Appended as history rather than replacing the last one, so a change of
        mind is auditable and an earlier judgement is never silently lost. The
        current verdict is mirrored onto the server for filtering.

        A human verdict is authoritative and is not overwritten by later
        classification (use case UC-79); the classifier's own scores are left
        untouched so the disagreement stays visible.
        """
        server = await self.get(server_id)

        self.session.add(
            ServerReview(
                server_id=server.id,
                user_id=user_id,
                status=status,
                note=note,
            )
        )
        server.review_status = status

        if status is ReviewStatus.BLOCKED:
            await self._block(server, user_id=user_id, reason=note)

        await self.session.flush()
        logger.info(
            "Recorded server review",
            extra={"server_id": server.id, "status": status.value, "user_id": user_id},
        )
        return server

    async def _block(
        self, server: DiscordServer, *, user_id: int | None, reason: str | None
    ) -> None:
        """Add a community to the blocklist (use case UC-39).

        Keyed by guild ID and invite code rather than row id, so the block
        survives the community being rediscovered through a different source or
        a different invite.
        """
        invite_code = server.invites[0].invite_code if server.invites else None

        existing = (
            (
                await self.session.execute(
                    select(BlockedServer).where(
                        (BlockedServer.guild_id == server.guild_id)
                        if server.guild_id
                        else (BlockedServer.invite_code == invite_code)
                    )
                )
            )
            .scalars()
            .first()
        )
        if existing is not None:
            return

        if not server.guild_id and not invite_code:
            # Nothing durable to key on; the review status alone will have to
            # carry it until the community is validated.
            logger.info(
                "Blocked a community with no durable identifier",
                extra={"server_id": server.id},
            )
            return

        self.session.add(
            BlockedServer(
                guild_id=server.guild_id,
                invite_code=invite_code,
                name=server.name,
                reason=reason,
                blocked_by_user_id=user_id,
            )
        )

    async def review_many(
        self,
        server_ids: list[int],
        status: ReviewStatus,
        *,
        user_id: int | None = None,
    ) -> int:
        """Apply one verdict to several communities (use case UC-87)."""
        reviewed = 0
        for server_id in server_ids:
            try:
                await self.review(server_id, status, user_id=user_id)
            except NotFoundError:
                # A row deleted between selection and submission is not an
                # error worth failing the whole batch over.
                continue
            reviewed += 1
        return reviewed

    async def mark_seen(self, server: DiscordServer) -> None:
        """Record that a community was encountered again (use case UC-64)."""
        server.last_seen_at = datetime.now(UTC)
        await self.session.flush()


def _best_invite_status(server: DiscordServer) -> InviteStatus:
    """The most encouraging status among a community's invites.

    A community with one expired and one working invite is reachable. Reporting
    it as expired would hide a live community from the default filters
    (use case UC-63).
    """
    if not server.invites:
        return InviteStatus.UNKNOWN

    order = [
        InviteStatus.VALID,
        InviteStatus.UNKNOWN,
        InviteStatus.UNAVAILABLE,
        InviteStatus.EXPIRED,
        InviteStatus.INVALID,
    ]
    statuses = {invite.status for invite in server.invites}
    for status in order:
        if status in statuses:
            return status
    return InviteStatus.UNKNOWN


def _primary_invite_url(server: DiscordServer) -> str | None:
    """A working invite if there is one, otherwise any."""
    if not server.invites:
        return None
    for invite in server.invites:
        if invite.status is InviteStatus.VALID:
            return invite.invite_url
    return server.invites[0].invite_url


def _primary_source(server: DiscordServer) -> str | None:
    """Where the community was first found."""
    if not server.sources:
        return None
    first = min(server.sources, key=lambda entry: entry.discovered_at)
    return first.source_type.value
