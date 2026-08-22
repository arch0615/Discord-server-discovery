"""Keyword queries."""

from __future__ import annotations

from sqlalchemy import Select, select
from sqlalchemy.orm import joinedload

from backend.core.enums import KeywordType
from backend.models.occupation import Keyword
from backend.repositories.base import Repository


class KeywordRepository(Repository[Keyword]):
    model = Keyword

    def base_query(self) -> Select[tuple[Keyword]]:
        """Keyword list with its occupation eagerly loaded.

        Joined rather than lazy-loaded because the keywords table always shows
        the occupation name, and a lazy load there is one query per row.
        """
        return (
            select(Keyword)
            .options(joinedload(Keyword.occupation))
            .order_by(Keyword.priority.desc(), Keyword.keyword)
        )

    async def existing_texts(self, occupation_id: int, keyword_type: KeywordType) -> set[str]:
        """Normalised keywords already stored for this occupation and type.

        Used to skip duplicates on a bulk paste without issuing one SELECT per
        pasted line (use case UC-07).
        """
        statement = select(Keyword.keyword).where(
            Keyword.occupation_id == occupation_id,
            Keyword.keyword_type == keyword_type,
        )
        return set((await self.session.execute(statement)).scalars().all())

    async def for_occupation(
        self, occupation_id: int, *, active_only: bool = True
    ) -> list[Keyword]:
        """Keywords feeding query generation for one occupation."""
        statement = self.base_query().where(Keyword.occupation_id == occupation_id)
        if active_only:
            statement = statement.where(Keyword.active.is_(True))
        return list((await self.session.execute(statement)).scalars().unique().all())
