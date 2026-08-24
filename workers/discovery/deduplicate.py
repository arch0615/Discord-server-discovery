"""Finding duplicate community records (use case UC-19)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.logging import get_logger
from backend.models.server import DiscordInvite, DiscordServer
from backend.services.discovery.deduplication import DeduplicationService
from workers.app import celery_app
from workers.base import TaskResult, with_session
from workers.retries import policy

logger = get_logger(__name__)


async def deduplicate_server_for(session: AsyncSession, server_id: int) -> TaskResult:
    """Look for an existing record describing the same community.

    Authoritative matches — guild ID, invite code — are merged. Name similarity
    is only flagged: a great many communities are called "Job Hub", and merging
    on resemblance destroys real records (docs/CONVENTIONS.md section 8).
    """
    server = await session.get(DiscordServer, server_id)
    if server is None:
        return TaskResult.empty(f"No server with id {server_id}")

    if server.merged_into_id is not None:
        return TaskResult(ok=True, counts={"already_merged": 1}, ids=[])

    dedup = DeduplicationService(session)
    # Queried rather than read off the relationship: an instance already in the
    # session's identity map has not necessarily loaded it, and touching an
    # unloaded relationship from here raises rather than lazily loading.
    codes = list(
        (
            await session.execute(
                select(DiscordInvite.invite_code).where(DiscordInvite.server_id == server.id)
            )
        )
        .scalars()
        .all()
    )

    match = await dedup.find_existing(
        guild_id=server.guild_id,
        invite_codes=codes,
        name=server.name,
        exclude_id=server.id,
    )

    if not match.found or match.server is None:
        return TaskResult(ok=True, counts={"matches": 0}, ids=[])

    if match.is_authoritative:
        merged = await dedup.merge(server, match.server)
        return TaskResult(ok=True, counts={"merged": 1}, ids=[merged.id])

    candidate = await dedup.flag_candidate(server, match)
    return TaskResult(
        ok=True,
        counts={
            "flagged": 1 if candidate is not None else 0,
            "already_flagged": 0 if candidate is not None else 1,
        },
        ids=[match.server.id],
    )


async def deduplicate_sweep_for(session: AsyncSession, limit: int = 200) -> TaskResult:
    """Re-check recent records for duplicates.

    Runs after validation, when guild IDs are known. Before validation the only
    identifier available is the invite code, which is already checked at
    extraction time — so an earlier sweep would find nothing new.
    """
    servers = (
        (
            await session.execute(
                select(DiscordServer)
                .where(
                    DiscordServer.merged_into_id.is_(None),
                    DiscordServer.guild_id.is_not(None),
                )
                .order_by(DiscordServer.last_validated_at.desc().nullslast())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )

    for server in servers:
        deduplicate_server.delay(server.id)

    return TaskResult(
        ok=True,
        counts={"queued": len(servers)},
        ids=[server.id for server in servers],
    )


@celery_app.task(name="workers.discovery.deduplicate.server", bind=True, **policy())
def deduplicate_server(self: Any, server_id: int) -> dict[str, Any]:
    """Celery entry point for :func:`deduplicate_server_for`."""
    del self
    return with_session(lambda session: deduplicate_server_for(session, server_id)).to_dict()


@celery_app.task(name="workers.discovery.deduplicate.sweep")
def deduplicate_sweep(limit: int = 200) -> dict[str, Any]:
    """Celery entry point for :func:`deduplicate_sweep_for`."""
    return with_session(lambda session: deduplicate_sweep_for(session, limit)).to_dict()
