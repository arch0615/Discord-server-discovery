"""Search query queries."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Select, select

from backend.core.enums import SourceType
from backend.models.discovery import SearchQuery
from backend.repositories.base import Repository


class SearchQueryRepository(Repository[SearchQuery]):
    model = SearchQuery

    def base_query(self) -> Select[tuple[SearchQuery]]:
        """Queries ordered by measured effectiveness, best first."""
        return select(SearchQuery).order_by(
            SearchQuery.relevant_servers.desc(),
            SearchQuery.priority.desc(),
            SearchQuery.query,
        )

    async def get_existing(
        self, normalised: list[str], source_type: SourceType
    ) -> dict[str, SearchQuery]:
        """Fetch stored queries matching any of these normalised texts.

        Loaded in one statement rather than one lookup per query, so generating
        a few hundred queries costs a single round trip.
        """
        if not normalised:
            return {}

        statement = select(SearchQuery).where(
            SearchQuery.query_normalised.in_(normalised),
            SearchQuery.source_type == source_type,
        )
        rows = (await self.session.execute(statement)).scalars().all()
        return {row.query_normalised: row for row in rows}

    async def due_for_occupation(
        self, occupation_id: int, *, before: datetime, limit: int
    ) -> list[SearchQuery]:
        """Active queries for an occupation not run since ``before``."""
        statement = (
            select(SearchQuery)
            .where(
                SearchQuery.occupation_id == occupation_id,
                SearchQuery.active.is_(True),
                (SearchQuery.last_run_at.is_(None)) | (SearchQuery.last_run_at < before),
            )
            .order_by(SearchQuery.priority.desc(), SearchQuery.id)
            .limit(limit)
        )
        return list((await self.session.execute(statement)).scalars().all())
