"""Keyword management (use cases UC-06, UC-07)."""

from __future__ import annotations

from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import KeywordType
from backend.core.errors import ConflictError, NotFoundError
from backend.core.logging import get_logger
from backend.models.occupation import Keyword
from backend.repositories.keyword import KeywordRepository
from backend.repositories.occupation import OccupationRepository
from backend.schemas.keyword import (
    KeywordBulkCreate,
    KeywordBulkResult,
    KeywordCreate,
    KeywordRead,
    KeywordUpdate,
)

logger = get_logger(__name__)


class KeywordService:
    """Create, update, and bulk-load the terms that drive query generation."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = KeywordRepository(session)
        self.occupations = OccupationRepository(session)

    async def _require_occupation(self, occupation_id: int) -> None:
        if await self.occupations.get(occupation_id) is None:
            raise NotFoundError(f"No occupation with id {occupation_id}.")

    def _to_read(self, keyword: Keyword) -> KeywordRead:
        return KeywordRead(
            id=keyword.id,
            occupation_id=keyword.occupation_id,
            occupation_name=keyword.occupation.name,
            keyword=keyword.keyword,
            keyword_type=keyword.keyword_type,
            priority=keyword.priority,
            active=keyword.active,
            last_used_at=keyword.last_used_at,
            created_at=keyword.created_at,
        )

    def build_query(
        self,
        *,
        occupation_id: int | None = None,
        keyword_type: KeywordType | None = None,
        search: str | None = None,
        active_only: bool = False,
    ) -> Select[tuple[Keyword]]:
        """Filtered keyword listing."""
        statement = self.repo.base_query()

        if occupation_id is not None:
            statement = statement.where(Keyword.occupation_id == occupation_id)
        if keyword_type is not None:
            statement = statement.where(Keyword.keyword_type == keyword_type)
        if active_only:
            statement = statement.where(Keyword.active.is_(True))
        if search:
            statement = statement.where(Keyword.keyword.ilike(f"%{search.strip()}%"))

        return statement

    async def list_page(
        self,
        *,
        page: int,
        page_size: int,
        occupation_id: int | None = None,
        keyword_type: KeywordType | None = None,
        search: str | None = None,
        active_only: bool = False,
    ) -> tuple[list[KeywordRead], int]:
        """One page of keywords plus the total matching count."""
        statement = self.build_query(
            occupation_id=occupation_id,
            keyword_type=keyword_type,
            search=search,
            active_only=active_only,
        )
        rows, total = await self.repo.paginate(statement, page=page, page_size=page_size)
        return [self._to_read(row) for row in rows], total

    async def get(self, keyword_id: int) -> Keyword:
        keyword = await self.repo.get(keyword_id)
        if keyword is None:
            raise NotFoundError(f"No keyword with id {keyword_id}.")
        return keyword

    async def create(self, payload: KeywordCreate) -> KeywordRead:
        """Add one keyword.

        The text arrives already normalised by the schema, so the uniqueness
        check compares like with like.
        """
        await self._require_occupation(payload.occupation_id)

        existing = await self.repo.existing_texts(payload.occupation_id, payload.keyword_type)
        if payload.keyword in existing:
            raise ConflictError(
                f"{payload.keyword!r} is already a "
                f"{payload.keyword_type.value} keyword for this occupation."
            )

        keyword = Keyword(
            occupation_id=payload.occupation_id,
            keyword=payload.keyword,
            keyword_type=payload.keyword_type,
            priority=payload.priority,
            active=payload.active,
        )
        await self.repo.add(keyword)
        await self.session.refresh(keyword, ["occupation"])
        return self._to_read(keyword)

    async def bulk_create(self, payload: KeywordBulkCreate) -> KeywordBulkResult:
        """Add many keywords at once (use case UC-07).

        The payload has already been normalised and de-duplicated against
        itself; this checks it against what is stored. Duplicates are reported
        rather than treated as an error, so pasting a list that overlaps an
        existing one succeeds and says how much was new.
        """
        await self._require_occupation(payload.occupation_id)

        existing = await self.repo.existing_texts(payload.occupation_id, payload.keyword_type)
        fresh = [word for word in payload.keywords if word not in existing]

        created: list[Keyword] = []
        for word in fresh:
            keyword = Keyword(
                occupation_id=payload.occupation_id,
                keyword=word,
                keyword_type=payload.keyword_type,
                priority=payload.priority,
                active=True,
            )
            self.session.add(keyword)
            created.append(keyword)

        await self.session.flush()
        for keyword in created:
            await self.session.refresh(keyword, ["occupation"])

        logger.info(
            "Bulk created keywords",
            extra={
                "occupation_id": payload.occupation_id,
                "created": len(created),
                "skipped": len(payload.keywords) - len(fresh),
            },
        )

        return KeywordBulkResult(
            created=len(created),
            skipped_duplicates=len(payload.keywords) - len(fresh),
            keywords=[self._to_read(keyword) for keyword in created],
        )

    async def update(self, keyword_id: int, payload: KeywordUpdate) -> KeywordRead:
        keyword = await self.get(keyword_id)
        changes = payload.model_dump(exclude_unset=True)

        new_text = changes.get("keyword", keyword.keyword)
        new_type = changes.get("keyword_type", keyword.keyword_type)
        if (new_text, new_type) != (keyword.keyword, keyword.keyword_type):
            existing = await self.repo.existing_texts(keyword.occupation_id, new_type)
            if new_text in existing:
                raise ConflictError(
                    f"{new_text!r} is already a {new_type.value} keyword for this occupation."
                )

        for field, value in changes.items():
            setattr(keyword, field, value)

        await self.session.flush()
        await self.session.refresh(keyword, ["occupation"])
        return self._to_read(keyword)

    async def delete(self, keyword_id: int) -> None:
        keyword = await self.get(keyword_id)
        await self.repo.delete(keyword)
        logger.info("Deleted keyword", extra={"keyword_id": keyword_id})
