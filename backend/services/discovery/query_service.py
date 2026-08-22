"""Persisting and scheduling generated search queries."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import SourceType
from backend.core.errors import NotFoundError
from backend.core.logging import get_logger
from backend.models.discovery import SearchQuery
from backend.repositories.keyword import KeywordRepository
from backend.repositories.occupation import OccupationRepository
from backend.repositories.query import SearchQueryRepository
from backend.services.discovery.query_generator import GeneratedQuery, QueryGenerator

logger = get_logger(__name__)

#: How long a query's results stay fresh enough not to re-ask. Re-running a
#: query hours after the last run spends quota to rediscover the same pages
#: (use case UC-76).
DEFAULT_MIN_INTERVAL = timedelta(hours=12)


class QueryService:
    """Generates queries, stores them, and decides which are due to run."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = SearchQueryRepository(session)
        self.occupations = OccupationRepository(session)
        self.keywords = KeywordRepository(session)

    async def generate_for_occupation(
        self,
        occupation_id: int,
        *,
        country: str | None = None,
        language: str | None = None,
        source_type: SourceType = SourceType.SEARCH_ENGINE,
        limit: int | None = None,
    ) -> list[GeneratedQuery]:
        """Produce ranked queries for an occupation without storing them."""
        occupation = await self.occupations.get(occupation_id)
        if occupation is None:
            raise NotFoundError(f"No occupation with id {occupation_id}.")

        keywords = await self.keywords.for_occupation(occupation_id, active_only=True)
        del language  # Reserved for locale-specific templates.

        return QueryGenerator(source_type=source_type).generate(
            occupation, keywords, country=country, limit=limit
        )

    async def persist(
        self,
        occupation_id: int,
        generated: list[GeneratedQuery],
        *,
        country: str | None = None,
        language: str | None = None,
        source_type: SourceType = SourceType.SEARCH_ENGINE,
    ) -> tuple[list[SearchQuery], int]:
        """Store generated queries, reusing existing rows.

        Returns (rows, created_count). A query that already exists keeps its
        accumulated performance counters — the whole value of the queries table
        is that history, so regenerating must never reset it.
        """
        existing = await self.repo.get_existing(
            [entry.normalised for entry in generated], source_type
        )

        rows: list[SearchQuery] = []
        created = 0

        for entry in generated:
            row = existing.get(entry.normalised)
            if row is not None:
                # Priority can rise if keyword priorities were tuned upward;
                # never lower it silently, since an operator may have raised it.
                row.priority = max(row.priority, _to_priority(entry.priority))
                rows.append(row)
                continue

            row = SearchQuery(
                occupation_id=occupation_id,
                query=entry.query,
                query_normalised=entry.normalised,
                source_type=source_type,
                country=country,
                language=language,
                priority=_to_priority(entry.priority),
                active=True,
            )
            self.session.add(row)
            rows.append(row)
            created += 1

        await self.session.flush()
        logger.info(
            "Persisted generated queries",
            extra={
                "occupation_id": occupation_id,
                "generated": len(generated),
                "created": created,
                "reused": len(generated) - created,
            },
        )
        return rows, created

    def select_due(
        self,
        rows: list[SearchQuery],
        *,
        limit: int,
        min_interval: timedelta = DEFAULT_MIN_INTERVAL,
        force: bool = False,
        now: datetime | None = None,
    ) -> tuple[list[SearchQuery], int]:
        """Pick which queries to run, skipping recently executed ones.

        Returns (due, skipped). With ``force`` the interval is ignored, which is
        how an operator deliberately re-runs a target (use case UC-76).
        """
        moment = now or datetime.now(UTC)
        cutoff = moment - min_interval

        due: list[SearchQuery] = []
        skipped = 0

        for row in sorted(rows, key=lambda entry: (-entry.priority, entry.id or 0)):
            if not row.active:
                continue
            if not force and row.last_run_at is not None and row.last_run_at > cutoff:
                skipped += 1
                continue
            due.append(row)
            if len(due) >= limit:
                break

        return due, skipped

    async def record_run(
        self,
        query: SearchQuery,
        *,
        result_count: int,
        servers_found: int = 0,
        relevant_servers: int = 0,
        now: datetime | None = None,
    ) -> None:
        """Update a query's performance counters after a run (use case UC-46).

        Counters accumulate rather than being replaced, so effectiveness is
        measured across every run instead of only the most recent one.
        """
        query.run_count += 1
        query.result_count += result_count
        query.servers_found += servers_found
        query.relevant_servers += relevant_servers
        query.last_run_at = now or datetime.now(UTC)
        await self.session.flush()


def _to_priority(score: int) -> int:
    """Map a 1-100 generator score onto the 1-10 stored priority scale."""
    return max(1, min(10, round(score / 10)))
