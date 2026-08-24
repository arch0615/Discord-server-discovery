"""Extracting Discord invites from fetched pages (use case UC-15)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import InviteStatus
from backend.core.logging import get_logger
from backend.models.discovery import SearchResult
from backend.models.server import DiscordInvite, DiscordServer, ServerSource
from backend.services.discovery.orchestrator import bump
from sources.crawler import cache as page_cache
from sources.crawler.fetcher import PageFetcher
from sources.crawler.parser import parse_page
from sources.discord.invites import extract_invites
from workers.app import celery_app
from workers.base import TaskResult, with_session
from workers.discord.validate import validate_invite
from workers.retries import policy

logger = get_logger(__name__)


async def extract_from_result_for(session: AsyncSession, result_id: int) -> TaskResult:
    """Find invites on a page and record any that are new.

    Idempotent by way of the invite-code unique constraint: an invite already
    known is attached to its existing record rather than duplicated, so this
    running twice produces the same database either way.

    Deduplication here is the cheap pass — by invite code, before validation.
    A known invite must not be revalidated, since that is the request budget
    this pipeline is most careful with.
    """
    result = await session.get(SearchResult, result_id)
    if result is None:
        return TaskResult.empty(f"No search result with id {result_id}")

    # The crawl stage has normally just parsed this page. Re-fetching it would
    # mean two requests to every site for one page, which is both wasteful and
    # worse etiquette than the sources deserve (docs/CONVENTIONS.md section 9).
    page = await page_cache.load(result.url)

    if page is None:
        fetcher = PageFetcher()
        try:
            fetched = await fetcher.fetch(result.url)
        finally:
            await fetcher.close()

        if not fetched.ok or fetched.html is None:
            return TaskResult(ok=True, counts={"invites_found": 0}, ids=[])

        page = parse_page(fetched.html, fetched.final_url or result.url)

    found = extract_invites(text=page.text, links=page.links, link_text=page.link_text)

    if not found:
        return TaskResult(ok=True, counts={"invites_found": 0}, ids=[])

    created_servers: list[int] = []
    queued_invites: list[int] = []
    new_invites = 0
    known = 0

    # Every lookup this loop needs, in two queries rather than three per
    # invite. A directory listing carries dozens of invites, and the round
    # trips were the cost of the stage rather than the work.
    codes = [invite.code for invite in found]
    existing_invites = {
        row.invite_code: row
        for row in (
            (
                await session.execute(
                    select(DiscordInvite).where(DiscordInvite.invite_code.in_(codes))
                )
            )
            .scalars()
            .all()
        )
    }
    attributed = set(
        (
            await session.execute(
                select(ServerSource.server_id).where(ServerSource.source_url == result.url)
            )
        )
        .scalars()
        .all()
    )

    for invite in found:
        existing = existing_invites.get(invite.code)

        if existing is not None:
            known += 1
            if existing.server_id is not None and existing.server_id not in attributed:
                _add_source(session, existing.server_id, result, invite.context)
                attributed.add(existing.server_id)
            continue

        # No lookup for an existing community here. It would ask whether any
        # server owns this invite code, and the batch query above has already
        # established that no invite with this code exists at all — so the
        # answer is always no, and asking cost a query per new invite.
        #
        # Named from the page for now. The real community name arrives when
        # the invite is validated.
        server = DiscordServer(
            name=(page.title or invite.code)[:200],
            description=invite.context,
            keyword_score=0,
            relevance_score=0,
        )
        session.add(server)
        await session.flush()
        created_servers.append(server.id)

        record = DiscordInvite(
            server_id=server.id,
            invite_code=invite.code,
            invite_url=invite.url,
            status=InviteStatus.UNKNOWN,
        )
        session.add(record)
        await session.flush()
        queued_invites.append(record.id)

        if server.id not in attributed:
            _add_source(session, server.id, result, invite.context)
            attributed.add(server.id)
        new_invites += 1

    await bump(
        session,
        result.job_id,
        invites_found=len(found),
        unique_servers=len(created_servers),
        duplicates_skipped=known,
    )
    await session.flush()

    # Only genuinely new invites are validated. A known invite has already been
    # resolved, and revalidating it here would spend the request budget this
    # pipeline guards most carefully.
    for invite_id in queued_invites:
        validate_invite.delay(invite_id)

    return TaskResult(
        ok=True,
        counts={
            "invites_found": len(found),
            "invites_new": new_invites,
            "invites_known": known,
            "servers_created": len(created_servers),
        },
        ids=created_servers,
    )


@celery_app.task(name="workers.discord.extract.from_result", bind=True, **policy())
def extract_from_result(self: Any, result_id: int) -> dict[str, Any]:
    """Celery entry point for :func:`extract_from_result_for`."""
    del self
    return with_session(lambda session: extract_from_result_for(session, result_id)).to_dict()


def _add_source(
    session: AsyncSession,
    server_id: int,
    result: SearchResult,
    context: str | None,
) -> None:
    """Record where a community was found, once per page.

    Every discovery is kept even when the community is already known — that
    table is what makes source effectiveness measurable (use case UC-20).

    Synchronous, and it does not check for an existing row: the caller holds
    the set of server ids already attributed to this page, read in one query
    before the loop rather than one per invite.
    """
    session.add(
        ServerSource(
            server_id=server_id,
            query_id=result.query_id,
            source_type=result.source_type,
            source_url=result.url,
            source_title=result.title,
            source_snippet=context or result.snippet,
        )
    )
