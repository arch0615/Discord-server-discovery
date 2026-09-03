"""Classifying discovered communities (use cases UC-21, UC-22)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.logging import get_logger
from backend.models.discovery import DiscoveryJob, SearchQuery
from backend.models.occupation import Occupation
from backend.models.server import DiscordServer, ServerSource
from backend.services.classification_service import ClassificationService
from backend.services.discovery.orchestrator import bump
from classification.ai.registry import build_classifier
from sources.signals import SignalReader
from workers.app import celery_app
from workers.base import TaskResult, with_session
from workers.retries import policy

logger = get_logger(__name__)


async def classify_server_for(
    session: AsyncSession,
    server_id: int,
    occupation_id: int | None = None,
    query: str | None = None,
    target_country: str | None = None,
    job_id: int | None = None,
) -> TaskResult:
    """Score and classify one community.

    Idempotent in effect rather than in cost: running twice appends a second
    history entry and produces the same current scores, but the second run
    spends another classification. That is why the pipeline queues this once
    per community rather than per source that mentioned it.
    """
    server = await session.get(DiscordServer, server_id)
    if server is None:
        return TaskResult.empty(f"No server with id {server_id}")

    if server.merged_into_id is not None:
        # Its records now belong to another community; classifying it would
        # write scores nobody reads.
        return TaskResult(ok=True, counts={"skipped_merged": 1}, ids=[])

    # The page that found it usually carries more signal than the invite.
    source = (
        (
            await session.execute(
                select(ServerSource)
                .where(ServerSource.server_id == server.id)
                .order_by(ServerSource.discovered_at)
                .limit(1)
            )
        )
        .scalars()
        .first()
    )

    # What the run was looking for, recovered from the community's own
    # provenance when the caller did not say.
    #
    # This is not a convenience. The pipeline reaches this task through invite
    # validation, which knows an invite id and nothing else, so every
    # classification the live pipeline performed arrived with no occupation, no
    # country and no query. That means no occupation keywords were loaded, so
    # every community was scored against an empty term list, no occupation link
    # was ever written, and geography had no hint to work from. Reading it back
    # off the source fixes every entry point at once — validation, a backfill,
    # a rescore — rather than threading four arguments through three tasks.
    if occupation_id is None or query is None or target_country is None:
        found_by = (
            await session.get(SearchQuery, source.query_id)
            if source is not None and source.query_id is not None
            else None
        )
        if found_by is not None:
            if occupation_id is None:
                occupation_id = found_by.occupation_id
            if query is None:
                query = found_by.query
            if target_country is None:
                target_country = found_by.country

    # A community found by browsing a directory has no query behind it, so the
    # job is the only thing that knows what was being looked for.
    if (occupation_id is None or target_country is None) and job_id is not None:
        job = await session.get(DiscoveryJob, job_id)
        if job is not None:
            if occupation_id is None:
                occupation_id = job.occupation_id
            if target_country is None:
                target_country = job.country

    occupation = (
        await session.get(Occupation, occupation_id) if occupation_id is not None else None
    )

    # Whether the site this community was found on permits its content being
    # shown to a model. Deferred rather than resolved here: answering costs a
    # robots.txt request, and the service only asks when the model would
    # actually run — which most candidates never reach.
    source_url = source.source_url if source else None

    async def ai_input_permitted() -> bool:
        signals = SignalReader()
        try:
            permitted = (await signals.for_url(source_url)).permits_ai_input
        finally:
            await signals.close()

        if not permitted:
            logger.info(
                "Source declines AI input; scoring by keywords only",
                extra={"server_id": server.id, "page_url": source_url},
            )
        return permitted

    classifier = build_classifier()
    try:
        outcome = await ClassificationService(session, classifier).classify_server(
            server,
            occupation=occupation,
            query=query,
            page_title=source.source_title if source else None,
            page_snippet=source.source_snippet if source else None,
            context=source.source_snippet if source else None,
            target_country=target_country,
            ai_input_permitted=ai_input_permitted,
        )
    finally:
        await classifier.close()

    if job_id is not None:
        # "Relevant" means it cleared the job's own minimum, not a global one:
        # a job launched with a threshold of 75 should not count a 61 as a find.
        job = await session.get(DiscoveryJob, job_id)
        threshold = job.min_relevance if job is not None else 60
        await bump(
            session,
            job_id,
            relevant_servers=1 if outcome.relevance_score >= threshold else 0,
        )

    return TaskResult(
        ok=True,
        counts={
            "keyword_score": outcome.keyword.score,
            "relevance_score": outcome.relevance_score,
            "used_ai": int(outcome.used_ai),
        },
        ids=[server.id],
    )


async def classify_unscored_for(
    session: AsyncSession, limit: int = 100, occupation_id: int | None = None
) -> TaskResult:
    """Queue communities that have never been classified.

    Picks up anything a failed classification left behind, so a provider outage
    delays classification rather than losing it.
    """
    statement = (
        select(DiscordServer)
        .where(
            DiscordServer.merged_into_id.is_(None),
            DiscordServer.keyword_score == 0,
        )
        .order_by(DiscordServer.first_discovered_at)
        .limit(limit)
    )
    servers = (await session.execute(statement)).scalars().all()

    for server in servers:
        classify_server.delay(server.id, occupation_id)

    return TaskResult(
        ok=True,
        counts={"queued": len(servers)},
        ids=[server.id for server in servers],
    )


@celery_app.task(
    name="workers.classification.classify_server",
    bind=True,
    # A classification costs money, so a failing one is not hammered.
    **policy(max_retries=2),
)
def classify_server(
    self: Any,
    server_id: int,
    occupation_id: int | None = None,
    query: str | None = None,
    target_country: str | None = None,
    job_id: int | None = None,
) -> dict[str, Any]:
    """Celery entry point for :func:`classify_server_for`."""
    del self
    return with_session(
        lambda session: classify_server_for(
            session, server_id, occupation_id, query, target_country, job_id
        )
    ).to_dict()


@celery_app.task(name="workers.classification.classify_unscored")
def classify_unscored(limit: int = 100, occupation_id: int | None = None) -> dict[str, Any]:
    """Celery entry point for :func:`classify_unscored_for`."""
    return with_session(
        lambda session: classify_unscored_for(session, limit, occupation_id)
    ).to_dict()
