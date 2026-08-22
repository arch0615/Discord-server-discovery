"""Occupation endpoints (use cases UC-03 to UC-05)."""

from __future__ import annotations

from fastapi import APIRouter, Query, status

from backend.api.deps import DbSession, RequireAdmin, RequireResearcher
from backend.schemas.occupation import (
    OccupationCreate,
    OccupationRead,
    OccupationUpdate,
)
from backend.services.occupation import OccupationService

router = APIRouter(prefix="/occupations", tags=["occupations"])


@router.get("", response_model=list[OccupationRead], summary="List occupations")
async def list_occupations(
    session: DbSession,
    _user: RequireResearcher,
    active_only: bool = Query(
        default=False, description="Limit to occupations used by automated discovery"
    ),
) -> list[OccupationRead]:
    """Every occupation with its keyword count, server count, and mean relevance."""
    return await OccupationService(session).list_all(active_only=active_only)


@router.get(
    "/{occupation_id}",
    response_model=OccupationRead,
    summary="Get an occupation",
    responses={404: {"description": "No such occupation"}},
)
async def get_occupation(
    occupation_id: int, session: DbSession, _user: RequireResearcher
) -> OccupationRead:
    return await OccupationService(session).read(occupation_id)


@router.post(
    "",
    response_model=OccupationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create an occupation",
    responses={409: {"description": "An occupation with that name already exists"}},
)
async def create_occupation(
    payload: OccupationCreate, session: DbSession, _user: RequireAdmin
) -> OccupationRead:
    service = OccupationService(session)
    occupation = await service.create(payload)
    await session.commit()
    return await service.read(occupation.id)


@router.patch(
    "/{occupation_id}",
    response_model=OccupationRead,
    summary="Update an occupation",
    responses={
        404: {"description": "No such occupation"},
        409: {"description": "An occupation with that name already exists"},
    },
)
async def update_occupation(
    occupation_id: int,
    payload: OccupationUpdate,
    session: DbSession,
    _user: RequireAdmin,
) -> OccupationRead:
    service = OccupationService(session)
    await service.update(occupation_id, payload)
    await session.commit()
    return await service.read(occupation_id)


@router.delete(
    "/{occupation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an occupation",
    responses={404: {"description": "No such occupation"}},
)
async def delete_occupation(
    occupation_id: int, session: DbSession, _user: RequireAdmin
) -> None:
    """Remove an occupation and its keywords.

    Prefer PATCH with active=false to retire an occupation: that stops new
    discovery while keeping its history intact (use case UC-05).
    """
    await OccupationService(session).delete(occupation_id)
    await session.commit()
