"""Discovery source catalogue and health (use cases UC-47, UC-60)."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter

from backend.api.deps import RequireResearcher
from backend.core.enums import SourceStatus, SourceType
from backend.core.logging import get_logger
from backend.schemas.source import SourceHealthRead, SourceRead
from sources.base import SourceAdapter
from sources.registry import (
    browsable_source_types,
    directories,
    directory_names,
    provider_for,
    searchable_source_types,
)

logger = get_logger(__name__)
router = APIRouter(prefix="/sources", tags=["sources"])

#: What each source type is, in the operator's terms. Sources with no adapter
#: are still listed: an operator asking "can I search Reddit?" deserves an
#: answer, and "not built yet" is one.
DESCRIPTIONS: dict[SourceType, str] = {
    SourceType.SEARCH_ENGINE: "A web search API. Paid and quota-limited.",
    SourceType.REDDIT: "Public Reddit posts, where invites are most often shared.",
    SourceType.DIRECTORY: (
        "Public Discord listing sites, browsed within what each one permits. "
        "See docs/SOURCES.md."
    ),
    SourceType.FORUM: "Community message boards.",
    SourceType.WEBSITE: "Pages found by crawling, rather than searched directly.",
    SourceType.MANUAL: "Communities entered by hand.",
}


def _describe(source_type: SourceType) -> SourceRead:
    """One source's catalogue entry, without contacting anything."""
    description = DESCRIPTIONS.get(source_type, "")

    if source_type in browsable_source_types():
        # Browsed rather than queried. Permission is a per-site fact found at
        # browse time, so availability here means only that an adapter exists.
        names = ", ".join(directory_names())
        return SourceRead(
            source_type=source_type,
            name=names or source_type.value,
            description=description,
            searchable=True,
            configured=True,
            available=True,
            reason=None,
        )

    if source_type not in searchable_source_types():
        return SourceRead(
            source_type=source_type,
            name=source_type.value,
            description=description,
            searchable=False,
            configured=False,
            available=False,
            reason="No adapter yet — this source cannot run a discovery query.",
        )

    provider = provider_for(source_type)
    if provider is None:
        # searchable_source_types() should make this impossible. An assert
        # would have expressed that, and would also have vanished under
        # python -O, leaving an unguarded None to be dereferenced instead.
        logger.error(
            "A searchable source has no adapter",
            extra={"source_type": source_type.value},
        )
        return SourceRead(
            source_type=source_type,
            name=source_type.value,
            description=description,
            searchable=False,
            configured=False,
            available=False,
            reason="This source is registered but its adapter could not be built.",
        )

    configured = provider.is_configured
    return SourceRead(
        source_type=source_type,
        name=provider.name,
        description=description,
        searchable=True,
        configured=configured,
        available=configured,
        reason=None if configured else "Credentials are not configured.",
    )


@router.get("", summary="Every discovery source and whether it can run")
async def list_sources(_user: RequireResearcher) -> list[SourceRead]:
    """The catalogue, cheap enough to call whenever a form is opened.

    Deliberately does not call any adapter's health check: this answers "can
    this source be selected", which is a configuration question, and a form
    should not wait on the network to render its checkboxes.
    """
    return [_describe(source_type) for source_type in SourceType]


@router.get("/health", summary="Live health of each source adapter")
async def source_health(_user: RequireResearcher) -> list[SourceHealthRead]:
    """Current state of every adapter (use cases UC-47, UC-60).

    Adapters are checked concurrently — they are independent, and checking them
    in sequence would make the page as slow as the sum of every source. Each
    adapter's own health check is documented not to spend request quota.
    """
    built = (provider_for(source_type) for source_type in searchable_source_types())
    providers: list[SourceAdapter] = [provider for provider in built if provider is not None]
    # Directories report health too: "this one serves a challenge" is exactly
    # the kind of thing an operator needs to see on this page.
    providers.extend(directories())

    try:
        results = await asyncio.gather(
            *(_check(provider) for provider in providers), return_exceptions=False
        )
    finally:
        await asyncio.gather(
            *(provider.close() for provider in providers), return_exceptions=True
        )

    return results


async def _check(provider: SourceAdapter) -> SourceHealthRead:
    """One adapter's health, with its own failure reported rather than raised.

    A source that cannot even answer a health check is itself a finding. Letting
    that propagate would make one broken adapter hide the state of all of them.
    """
    try:
        health = await provider.health_check()
    except Exception as error:
        logger.warning(
            "Source health check failed",
            extra={"provider": provider.name, "error_type": type(error).__name__},
        )
        return SourceHealthRead(
            name=provider.name,
            source_type=provider.source_type,
            status=SourceStatus.UNAVAILABLE,
            detail=f"The health check itself failed: {type(error).__name__}",
        )

    return SourceHealthRead(
        name=health.name,
        source_type=provider.source_type,
        status=health.status,
        detail=health.detail,
        checked_at=health.checked_at,
    )
