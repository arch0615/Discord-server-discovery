"""Occupation management (use cases UC-03 to UC-05)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.errors import ConflictError, NotFoundError
from backend.core.logging import get_logger
from backend.models.occupation import Occupation
from backend.repositories.occupation import OccupationRepository
from backend.schemas.occupation import (
    OccupationCreate,
    OccupationRead,
    OccupationUpdate,
)

logger = get_logger(__name__)


class OccupationService:
    """Create, update, and report on discovery targets."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = OccupationRepository(session)

    async def list_all(self, *, active_only: bool = False) -> list[OccupationRead]:
        """Every occupation, with its keyword and server aggregates.

        The aggregates come from two grouped queries rather than one per row, so
        the page costs a fixed number of round trips however many occupations
        exist.
        """
        occupations = await self.repo.list_all(active_only=active_only)
        aggregates = await self.repo.aggregates()

        return [
            OccupationRead(
                id=occupation.id,
                name=occupation.name,
                category=occupation.category,
                description=occupation.description,
                active=occupation.active,
                keyword_count=aggregates.get(occupation.id, (0, 0, None))[0],
                server_count=aggregates.get(occupation.id, (0, 0, None))[1],
                average_relevance=aggregates.get(occupation.id, (0, 0, None))[2],
                created_at=occupation.created_at,
            )
            for occupation in occupations
        ]

    async def read(self, occupation_id: int) -> OccupationRead:
        """One occupation with its aggregates populated.

        Single-item responses compute the same counts as the list endpoint. A
        response that silently reported zero keywords and zero servers for
        every occupation would be worse than omitting the fields.
        """
        occupation = await self.get(occupation_id)
        aggregates = await self.repo.aggregates()
        keywords, servers, average = aggregates.get(occupation.id, (0, 0, None))

        return OccupationRead(
            id=occupation.id,
            name=occupation.name,
            category=occupation.category,
            description=occupation.description,
            active=occupation.active,
            keyword_count=keywords,
            server_count=servers,
            average_relevance=average,
            created_at=occupation.created_at,
        )

    async def get(self, occupation_id: int) -> Occupation:
        """One occupation, or a 404."""
        occupation = await self.repo.get(occupation_id)
        if occupation is None:
            raise NotFoundError(f"No occupation with id {occupation_id}.")
        return occupation

    async def create(self, payload: OccupationCreate) -> Occupation:
        """Add a discovery target.

        Names are unique, and the conflict is reported explicitly rather than
        surfacing as a database integrity error.
        """
        if await self.repo.get_by_name(payload.name) is not None:
            raise ConflictError(f"An occupation named {payload.name!r} already exists.")

        occupation = Occupation(
            name=payload.name,
            category=payload.category,
            description=payload.description,
            active=payload.active,
        )
        await self.repo.add(occupation)
        logger.info(
            "Created occupation",
            extra={"occupation_id": occupation.id, "occupation_name": occupation.name},
        )
        return occupation

    async def update(self, occupation_id: int, payload: OccupationUpdate) -> Occupation:
        """Apply a partial update.

        Only fields present in the request are touched, so a client that knows
        about fewer fields cannot blank out the rest.
        """
        occupation = await self.get(occupation_id)
        changes = payload.model_dump(exclude_unset=True)

        if "name" in changes and changes["name"] != occupation.name:
            existing = await self.repo.get_by_name(changes["name"])
            if existing is not None and existing.id != occupation.id:
                raise ConflictError(
                    f"An occupation named {changes['name']!r} already exists."
                )

        for field, value in changes.items():
            setattr(occupation, field, value)

        await self.session.flush()
        logger.info(
            "Updated occupation",
            extra={"occupation_id": occupation.id, "fields": sorted(changes)},
        )
        return occupation

    async def set_active(self, occupation_id: int, *, active: bool) -> Occupation:
        """Enable or disable an occupation for automated discovery.

        Deactivating is preferred over deleting: it stops new discovery while
        preserving the servers, searches, keywords, and metrics already
        gathered (use case UC-05).
        """
        occupation = await self.get(occupation_id)
        occupation.active = active
        await self.session.flush()
        logger.info(
            "Set occupation active state",
            extra={"occupation_id": occupation.id, "active": active},
        )
        return occupation

    async def delete(self, occupation_id: int) -> None:
        """Remove an occupation and its keywords.

        Deliberately destructive and separate from deactivation. Servers already
        discovered survive; only the occupation and its keyword set are removed.
        """
        occupation = await self.get(occupation_id)
        await self.repo.delete(occupation)
        logger.info("Deleted occupation", extra={"occupation_id": occupation_id})
