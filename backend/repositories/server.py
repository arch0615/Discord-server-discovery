"""Discovered-community queries.

The filtering here is the busiest query path in the application, so it is
written once, in one place, against the composite indexes defined on the model.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import selectinload

from backend.models.occupation import Occupation
from backend.models.server import (
    DiscordInvite,
    DiscordServer,
    ServerOccupation,
    ServerSource,
)
from backend.repositories.base import Repository
from backend.schemas.server import ServerFilters

# Columns a client may sort by. An allowlist rather than free-form input, so a
# sort parameter cannot reach the SQL as an arbitrary identifier.
SORTABLE_COLUMNS = {
    "relevance_score": DiscordServer.relevance_score,
    "member_count": DiscordServer.member_count,
    "name": DiscordServer.name,
    "first_discovered_at": DiscordServer.first_discovered_at,
    "last_validated_at": DiscordServer.last_validated_at,
    "keyword_score": DiscordServer.keyword_score,
}


class ServerRepository(Repository[DiscordServer]):
    model = DiscordServer

    def base_query(self) -> Select[tuple[DiscordServer]]:
        """Server list with the relationships the table renders.

        ``populate_existing`` matters here: without it an instance already in
        the session returns with whatever relationships it was loaded with, so
        a read after a write in the same session can report stale data. Read
        endpoints should reflect the database, not the session's memory of it.
        """
        return (
            select(DiscordServer)
            .execution_options(populate_existing=True)
            .options(
                selectinload(DiscordServer.invites),
                selectinload(DiscordServer.sources),
                selectinload(DiscordServer.occupation_links).selectinload(
                    ServerOccupation.occupation
                ),
            )
        )

    def apply_filters(
        self, statement: Select[tuple[DiscordServer]], filters: ServerFilters
    ) -> Select[tuple[DiscordServer]]:
        """Narrow a statement by the operator's filters (use case UC-32)."""
        if filters.search:
            pattern = f"%{filters.search.strip()}%"
            statement = statement.where(
                or_(
                    DiscordServer.name.ilike(pattern),
                    DiscordServer.description.ilike(pattern),
                    DiscordServer.industry.ilike(pattern),
                )
            )

        if filters.occupation:
            statement = statement.where(
                DiscordServer.occupation_links.any(
                    ServerOccupation.occupation.has(Occupation.name == filters.occupation)
                )
            )

        if filters.country:
            statement = statement.where(DiscordServer.country == filters.country)

        if filters.language:
            statement = statement.where(DiscordServer.language == filters.language)

        if filters.review_status:
            statement = statement.where(DiscordServer.review_status == filters.review_status)

        if filters.invite_status:
            statement = statement.where(
                DiscordServer.invites.any(DiscordInvite.status == filters.invite_status)
            )

        if filters.source:
            statement = statement.where(
                DiscordServer.sources.any(ServerSource.source_type == filters.source)
            )

        if filters.min_relevance is not None:
            # A read-time filter only. Everything discovered is stored
            # regardless of score, so the history can be re-scored later
            # (docs/CONVENTIONS.md section 7).
            statement = statement.where(DiscordServer.relevance_score >= filters.min_relevance)

        if filters.min_members is not None:
            # Servers with no public member count are excluded rather than
            # treated as zero — the two are different facts (use case UC-31).
            statement = statement.where(
                DiscordServer.member_count.is_not(None),
                DiscordServer.member_count >= filters.min_members,
            )

        if filters.discovered_after is not None:
            statement = statement.where(
                DiscordServer.first_discovered_at >= filters.discovered_after
            )

        return statement

    def apply_sort(
        self, statement: Select[tuple[DiscordServer]], filters: ServerFilters
    ) -> Select[tuple[DiscordServer]]:
        """Order a statement, falling back to relevance for unknown keys."""
        column = SORTABLE_COLUMNS.get(filters.sort, DiscordServer.relevance_score)
        direction = column.desc() if filters.order == "desc" else column.asc()

        # NULLs last in both directions: a server with no member count should
        # not lead the list when sorting by size.
        ordering = direction.nullslast() if filters.order == "desc" else direction.nullsfirst()
        # id is a stable tiebreaker, so pagination cannot repeat or skip a row
        # when several share a score.
        return statement.order_by(ordering, DiscordServer.id.desc())

    async def search(
        self, filters: ServerFilters, *, page: int, page_size: int
    ) -> tuple[list[DiscordServer], int]:
        """One filtered, sorted page plus the total matching count."""
        return await self.paginate(
            self.filtered_query(filters), page=page, page_size=page_size
        )

    def filtered_query(self, filters: ServerFilters) -> Select[tuple[DiscordServer]]:
        """The filtered, sorted statement behind a list or an export."""
        return self.apply_sort(self.apply_filters(self.base_query(), filters), filters)

    async def count_filtered(self, filters: ServerFilters) -> int:
        """How many rows an export would produce, before producing any."""
        return await self.count(self.apply_filters(select(DiscordServer), filters))

    async def stream(
        self, statement: Select[tuple[DiscordServer]], *, batch_size: int
    ) -> AsyncIterator[Sequence[DiscordServer]]:
        """Yield an ordered result in batches.

        Exports can be far larger than a page, and holding the whole result in
        memory to serialise it defeats the point of streaming the response. The
        statement is already ordered with an id tiebreaker, so offset paging
        cannot repeat or drop a row between batches.
        """
        offset = 0
        while True:
            rows = (
                (await self.session.execute(statement.offset(offset).limit(batch_size)))
                .unique()
                .scalars()
                .all()
            )
            if not rows:
                return
            yield rows
            if len(rows) < batch_size:
                return
            offset += batch_size
            # The caller has finished with this batch by the time the generator
            # resumes. Dropping it keeps the identity map from growing to hold
            # the whole export, which is what streaming exists to avoid. Only
            # these rows are expunged — expunge_all would also detach the
            # authenticated user the request dependency loaded into the session.
            for row in rows:
                self.session.expunge(row)

    async def get_detail(self, server_id: int) -> DiscordServer | None:
        """One community with everything the detail page shows."""
        statement = self.base_query().where(DiscordServer.id == server_id)
        return (await self.session.execute(statement)).scalars().unique().one_or_none()

    async def get_by_guild_id(self, guild_id: str) -> DiscordServer | None:
        """Deduplication priority 1: the authoritative identity."""
        statement = select(DiscordServer).where(DiscordServer.guild_id == guild_id)
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def get_by_invite_code(self, invite_code: str) -> DiscordServer | None:
        """Deduplication priority 2: exact invite-code match."""
        statement = (
            select(DiscordServer)
            .join(DiscordInvite, DiscordInvite.server_id == DiscordServer.id)
            .where(DiscordInvite.invite_code == invite_code)
        )
        return (await self.session.execute(statement)).scalars().first()

    async def count_by_country(self, limit: int = 10) -> list[tuple[str, int]]:
        """Server counts grouped by inferred country, largest first."""
        statement = (
            select(DiscordServer.country, func.count(DiscordServer.id))
            .where(DiscordServer.country.is_not(None))
            .group_by(DiscordServer.country)
            .order_by(func.count(DiscordServer.id).desc())
            .limit(limit)
        )
        return [
            (country, int(count))
            for country, count in (await self.session.execute(statement)).all()
            if country is not None
        ]
