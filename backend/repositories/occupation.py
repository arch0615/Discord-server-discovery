"""Occupation queries."""

from __future__ import annotations

from sqlalchemy import Select, func, select
from sqlalchemy.orm import selectinload

from backend.models.occupation import Keyword, Occupation
from backend.models.server import DiscordServer, ServerOccupation
from backend.repositories.base import Repository


class OccupationRepository(Repository[Occupation]):
    model = Occupation

    async def get_by_name(self, name: str) -> Occupation | None:
        """Look up by exact name; names are unique."""
        statement = select(Occupation).where(Occupation.name == name.strip())
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def list_all(self, *, active_only: bool = False) -> list[Occupation]:
        """All occupations, optionally limited to active ones."""
        statement: Select[tuple[Occupation]] = (
            select(Occupation)
            .options(selectinload(Occupation.keywords))
            .order_by(Occupation.category, Occupation.name)
        )
        if active_only:
            statement = statement.where(Occupation.active.is_(True))
        return list((await self.session.execute(statement)).scalars().unique().all())

    async def aggregates(self) -> dict[int, tuple[int, int, float | None]]:
        """Per-occupation keyword count, server count, and mean relevance.

        Computed in two grouped queries rather than per row, so the occupations
        page costs a constant number of round trips regardless of how many
        occupations exist.
        """
        keyword_rows = (
            await self.session.execute(
                select(Keyword.occupation_id, func.count(Keyword.id))
                .where(Keyword.active.is_(True))
                .group_by(Keyword.occupation_id)
            )
        ).all()
        keyword_counts: dict[int, int] = {
            occupation_id: int(count) for occupation_id, count in keyword_rows
        }

        server_rows = (
            await self.session.execute(
                select(
                    ServerOccupation.occupation_id,
                    func.count(func.distinct(ServerOccupation.server_id)),
                    func.avg(DiscordServer.relevance_score),
                )
                .join(DiscordServer, DiscordServer.id == ServerOccupation.server_id)
                .group_by(ServerOccupation.occupation_id)
            )
        ).all()

        result: dict[int, tuple[int, int, float | None]] = {}
        for occupation_id, server_count, average in server_rows:
            result[occupation_id] = (
                keyword_counts.get(occupation_id, 0),
                int(server_count),
                float(average) if average is not None else None,
            )

        # Occupations with keywords but no servers yet still need a row.
        for occupation_id, count in keyword_counts.items():
            result.setdefault(occupation_id, (count, 0, None))

        return result
