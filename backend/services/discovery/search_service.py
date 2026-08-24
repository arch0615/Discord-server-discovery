"""Running searches and persisting their results."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.logging import get_logger
from backend.models.discovery import SearchQuery, SearchResult
from sources.base import SearchProvider, SearchResultItem
from sources.errors import ProviderError, ProviderNotConfigured

logger = get_logger(__name__)


class SearchService:
    """Executes queries against a provider and stores what comes back."""

    def __init__(self, session: AsyncSession, provider: SearchProvider | None = None) -> None:
        """A provider is only needed to run a query.

        Storing results needs none: a directory browse produces the same
        result rows without ever having asked anyone a question, and making it
        pass a search provider it does not use would be a lie for the type
        checker's benefit.
        """
        self.session = session
        self._provider = provider

    @property
    def provider(self) -> SearchProvider:
        """The provider, for the paths that actually query one."""
        if self._provider is None:
            raise RuntimeError(
                "This SearchService was created without a provider; only "
                "store_results is available."
            )
        return self._provider

    async def run_query(
        self,
        query: SearchQuery,
        *,
        job_id: int | None = None,
        limit: int = 20,
    ) -> tuple[list[SearchResult], int]:
        """Execute one query and persist its results.

        Returns (stored rows, total returned). A provider failure propagates:
        the caller decides whether one source failing should stop a job, and
        the answer is normally no (use case UC-42).
        """
        items = await self.provider.search(query.query, limit=limit)
        stored = await self.store_results(items, query=query, job_id=job_id)

        logger.info(
            "Executed search query",
            extra={
                "query_id": query.id,
                "provider": self.provider.name,
                "returned": len(items),
                "stored": len(stored),
            },
        )
        return stored, len(items)

    async def store_results(
        self,
        items: list[SearchResultItem],
        *,
        query: SearchQuery | None = None,
        job_id: int | None = None,
    ) -> list[SearchResult]:
        """Persist results, skipping URLs already stored for this job.

        The same page legitimately appears in several queries' results. Storing
        it once per job keeps the crawl queue from fetching it repeatedly, while
        still letting a different job re-examine it later.
        """
        if not items:
            return []

        urls = [item.url for item in items if item.url]
        existing: set[str] = set()

        if job_id is not None and urls:
            existing = set(
                (
                    await self.session.execute(
                        select(SearchResult.url).where(
                            SearchResult.job_id == job_id,
                            SearchResult.url.in_(urls),
                        )
                    )
                )
                .scalars()
                .all()
            )

        stored: list[SearchResult] = []
        seen_in_batch: set[str] = set()

        for item in items:
            if not item.url or item.url in existing or item.url in seen_in_batch:
                continue
            seen_in_batch.add(item.url)

            row = SearchResult(
                job_id=job_id,
                query_id=query.id if query is not None else None,
                source_type=item.source_type,
                title=item.title,
                url=item.url,
                snippet=item.snippet,
                rank=item.rank,
                raw_data=item.raw or None,
            )
            self.session.add(row)
            stored.append(row)

        await self.session.flush()
        return stored


async def run_query_safely(
    service: SearchService, query: SearchQuery, *, job_id: int | None = None
) -> tuple[list[SearchResult], int, str | None]:
    """Run a query, converting a source failure into a reported outcome.

    Returns (stored, returned, error). A discovery job uses this so one failing
    source degrades that source's contribution rather than ending the job
    (use case UC-42).
    """
    try:
        stored, returned = await service.run_query(query, job_id=job_id)
    except ProviderNotConfigured:
        # Not an error: the source was never set up, so there is nothing to
        # report beyond skipping it.
        return [], 0, None
    except ProviderError as error:
        logger.warning(
            "Search query failed",
            extra={
                "query_id": query.id,
                "provider": service.provider.name,
                "error_type": type(error).__name__,
            },
        )
        return [], 0, f"{type(error).__name__}: {error}"

    return stored, returned, None
