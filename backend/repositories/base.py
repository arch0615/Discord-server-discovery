"""Shared repository behaviour."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.base import Base


class Repository[ModelT: Base]:
    """Generic data access for one model.

    A repository never commits. The caller owns the transaction boundary, so a
    handler can group several repository calls into one atomic unit.
    """

    model: type[ModelT]

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, entity_id: int) -> ModelT | None:
        """Fetch by primary key, or None."""
        return await self.session.get(self.model, entity_id)

    async def add(self, entity: ModelT) -> ModelT:
        """Stage a new row and flush so its generated id is available."""
        self.session.add(entity)
        await self.session.flush()
        return entity

    async def delete(self, entity: ModelT) -> None:
        """Stage a row for deletion."""
        await self.session.delete(entity)

    async def count(self, statement: Select[Any] | None = None) -> int:
        """Count rows matching a statement, or all rows when none is given."""
        if statement is None:
            statement = select(self.model)
        subquery = statement.with_only_columns(
            func.count(), maintain_column_froms=True
        ).order_by(None)
        return int((await self.session.execute(subquery)).scalar_one())

    async def paginate(
        self, statement: Select[Any], *, page: int, page_size: int
    ) -> tuple[list[ModelT], int]:
        """Return one page of rows plus the unpaginated total.

        The count runs against the same filtered statement, so the total always
        describes the same population the page was drawn from.
        """
        total = await self.count(statement)
        offset = (page - 1) * page_size
        result = await self.session.execute(statement.offset(offset).limit(page_size))
        return list(result.scalars().unique().all()), total
