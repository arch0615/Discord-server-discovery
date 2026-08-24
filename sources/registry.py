"""Which adapter serves which source type.

A discovery job names the sources it wants; this is what turns those names into
adapters. Kept in one place so adding a source is one entry here rather than a
branch in every caller, and so a source that is not configured is skipped
rather than failing a job (use case UC-42).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from backend.core.enums import SourceType
from backend.core.logging import get_logger
from sources.base import SearchProvider

logger = get_logger(__name__)

#: Constructed lazily. Importing every adapter at module scope would pull in
#: every provider's dependencies to answer a question about one of them.
_BUILDERS: dict[SourceType, Callable[[], SearchProvider]] = {}


def _register() -> dict[SourceType, Callable[[], SearchProvider]]:
    if _BUILDERS:
        return _BUILDERS

    from sources.reddit.search import RedditSearchProvider
    from sources.search.brave import BraveSearchProvider

    _BUILDERS[SourceType.SEARCH_ENGINE] = BraveSearchProvider
    _BUILDERS[SourceType.REDDIT] = RedditSearchProvider
    return _BUILDERS


def searchable_source_types() -> tuple[SourceType, ...]:
    """Source types that can answer a query.

    Sources that are crawled rather than queried are absent, so a job asking
    for one does not generate queries that nothing will ever run.
    """
    return tuple(_register())


def provider_for(source_type: SourceType) -> SearchProvider | None:
    """Build the adapter for one source type, or None if there is not one."""
    builder = _register().get(source_type)
    return builder() if builder else None


def configured_source_types(wanted: Iterable[SourceType]) -> list[SourceType]:
    """Narrow requested sources to those that can actually run.

    A source without credentials is skipped rather than reported as failing —
    nothing is broken, it simply was not set up — but it is logged, because an
    operator who ticked Reddit and got no Reddit results deserves to find out
    why without reading the source.
    """
    usable: list[SourceType] = []

    for source_type in wanted:
        provider = provider_for(source_type)
        if provider is None:
            logger.info(
                "Source has no adapter; skipping",
                extra={"source_type": source_type.value},
            )
            continue
        if not provider.is_configured:
            logger.warning(
                "Source is not configured; skipping",
                extra={"source_type": source_type.value, "provider": provider.name},
            )
            continue
        usable.append(source_type)

    return usable
