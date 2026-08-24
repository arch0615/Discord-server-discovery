"""Validating public Discord invites (use cases UC-17, UC-18, UC-53)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import InviteStatus
from backend.core.logging import get_logger
from backend.models.server import DiscordInvite, DiscordServer
from backend.services.discovery.deduplication import DeduplicationService
from sources.discord.validator import (
    DiscordInviteValidator,
    ValidationResult,
    next_check_at,
)
from workers.app import celery_app
from workers.base import TaskResult, with_session
from workers.classification.classify import classify_server
from workers.retries import policy

logger = get_logger(__name__)

#: How many invites one scheduled sweep will check. A bound rather than "all of
#: them": at ten thousand invites an unbounded sweep is a burst Discord will
#: notice, and the remainder is picked up by the next run.
REVALIDATION_BATCH = 100


async def validate_invite_for(session: AsyncSession, invite_id: int) -> TaskResult:
    """Resolve one invite and record what Discord said.

    Idempotent: checking an invite twice produces the same stored state, at the
    cost of one request.
    """
    invite = await session.get(DiscordInvite, invite_id)
    if invite is None:
        return TaskResult.empty(f"No invite with id {invite_id}")

    validator = DiscordInviteValidator()
    try:
        result = await validator.validate(invite.invite_code)
    finally:
        await validator.close()

    if result.skipped:
        # We never asked, so the invite keeps whatever state it had. Giving it
        # a status it did not earn would be worse than leaving it alone.
        invite.next_check_at = next_check_at(InviteStatus.UNKNOWN)
        invite.last_error = result.error
        await session.flush()
        return TaskResult(ok=True, counts={"skipped": 1}, ids=[], error=result.error)

    invite.status = result.status
    invite.last_checked_at = result.checked_at
    invite.last_error = result.error
    invite.check_attempts += 1
    invite.next_check_at = next_check_at(result.status, attempts=invite.check_attempts)

    merged_into: int | None = None

    if result.metadata is not None and invite.server_id is not None:
        server = await session.get(DiscordServer, invite.server_id)
        if server is not None:
            merged_into = await _apply_metadata(session, server, result, invite)

    await session.flush()

    # Classify the surviving record. When this invite's community was merged
    # away, the target is what needs scoring — classifying the merged-away row
    # would write scores nobody reads.
    target_id = merged_into or invite.server_id
    if target_id is not None and result.status is InviteStatus.VALID:
        classify_server.delay(target_id)

    return TaskResult(
        ok=True,
        counts={"validated": 1, "merged": 1 if merged_into else 0},
        ids=[merged_into] if merged_into else [],
    )


async def _apply_metadata(
    session: AsyncSession,
    server: DiscordServer,
    result: ValidationResult,
    invite: DiscordInvite,
) -> int | None:
    """Record public metadata and merge on guild ID if a twin is now visible.

    This is the second deduplication pass. Guild ID only becomes known once an
    invite resolves, so it cannot be checked earlier — and it is the only
    authoritative identifier, which makes this the pass that actually collapses
    communities discovered through different invites.
    """
    metadata = result.metadata
    if metadata is None:
        return None

    if metadata.name:
        server.name = metadata.name[:200]
    if metadata.description and not server.description:
        server.description = metadata.description
    if metadata.icon_url:
        server.icon_url = metadata.icon_url
    # Counts are only written when Discord reported one. A null means "not
    # publicly available" and must not become a zero.
    if metadata.member_count is not None:
        server.member_count = metadata.member_count
    if metadata.online_count is not None:
        server.online_count = metadata.online_count

    now = datetime.now(UTC)
    server.last_validated_at = now
    server.last_seen_at = now

    if not metadata.guild_id:
        return None

    dedup = DeduplicationService(session)
    match = await dedup.find_existing(guild_id=metadata.guild_id, exclude_id=server.id)

    if match.found and match.is_authoritative and match.server is not None:
        merged = await dedup.merge(server, match.server)
        logger.info(
            "Merged on guild id after validation",
            extra={
                "source_id": server.id,
                "target_id": merged.id,
                "invite_code": invite.invite_code,
            },
        )
        return merged.id

    server.guild_id = metadata.guild_id
    return None


async def revalidate_due_for(
    session: AsyncSession, limit: int = REVALIDATION_BATCH
) -> TaskResult:
    """Queue invites whose next check is due (use case UC-53).

    Bounded per run. At ten thousand invites an unbounded sweep is a burst
    Discord will notice; the remainder is picked up by the next scheduled run.
    """
    now = datetime.now(UTC)
    due = (
        (
            await session.execute(
                select(DiscordInvite)
                .where(
                    DiscordInvite.next_check_at.is_not(None),
                    DiscordInvite.next_check_at <= now,
                )
                .order_by(DiscordInvite.next_check_at)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )

    for invite in due:
        validate_invite.delay(invite.id)

    return TaskResult(
        ok=True,
        counts={"queued": len(due)},
        ids=[invite.id for invite in due],
    )


@celery_app.task(
    name="workers.discord.validate.invite",
    bind=True,
    # One retry only, and a long floor before it. Discord's limits are per IP
    # and retrying into one is how a temporary limit becomes a ban — the
    # scheduled revalidation pass will pick the invite up later regardless.
    **policy(max_retries=1, retry_backoff=60),
)
def validate_invite(self: Any, invite_id: int) -> dict[str, Any]:
    """Celery entry point for :func:`validate_invite_for`.

    Deliberately low on retries. A failed validation is rescheduled by its
    next-check timestamp rather than retried immediately: the usual cause is a
    rate limit, and retrying into one is how a temporary limit becomes a ban.
    """
    del self
    return with_session(lambda session: validate_invite_for(session, invite_id)).to_dict()


@celery_app.task(name="workers.discord.revalidate.due")
def revalidate_due(limit: int = REVALIDATION_BATCH) -> dict[str, Any]:
    """Celery entry point for :func:`revalidate_due_for`."""
    return with_session(lambda session: revalidate_due_for(session, limit)).to_dict()
