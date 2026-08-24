"""Dashboard aggregates (use cases UC-02 to UC-07).

Every figure here is computed by the database rather than by loading rows and
counting them in Python. The dashboard is the first screen an operator sees, so
it must stay fast as the table grows past the point where loading it is
possible at all.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, time, timedelta

from pydantic import ValidationError
from sqlalchemy import Select, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import InviteStatus, JobStatus, RelevanceBand
from backend.core.logging import get_logger
from backend.core.redis import cache_get, cache_set
from backend.models.discovery import DiscoveryJob
from backend.models.occupation import Occupation
from backend.models.server import (
    DiscordInvite,
    DiscordServer,
    ServerOccupation,
    ServerSource,
)
from backend.schemas.dashboard import CategoryCount, DashboardStats, TimeSeriesPoint

logger = get_logger(__name__)

#: How long a categorical breakdown is served from cache. Short enough that
#: the dashboard tracks a running discovery job, long enough that opening it
#: repeatedly does not re-count the corpus each time.
BREAKDOWN_TTL_SECONDS = 60

#: Slices shown in a categorical breakdown before the rest is folded into a
#: single "Other". A chart with forty labels communicates less than one with
#: eight (docs/CONVENTIONS.md section 11).
TOP_N = 8

#: Score at or above which a community is worth an operator's attention. Matches
#: the "strong" band rather than being a second, quietly different threshold.
HIGH_RELEVANCE = 75.0

#: Band order, highest first, so a distribution chart reads left to right the
#: way the bands are ranked rather than alphabetically.
BAND_ORDER: tuple[tuple[RelevanceBand, float, float], ...] = (
    (RelevanceBand.EXCELLENT, 90.0, 101.0),
    (RelevanceBand.STRONG, 75.0, 90.0),
    (RelevanceBand.POSSIBLE, 60.0, 75.0),
    (RelevanceBand.WEAK, 40.0, 60.0),
    (RelevanceBand.IRRELEVANT, 0.0, 40.0),
)

BAND_LABELS: dict[RelevanceBand, str] = {
    RelevanceBand.EXCELLENT: "Excellent",
    RelevanceBand.STRONG: "Strong",
    RelevanceBand.POSSIBLE: "Possible",
    RelevanceBand.WEAK: "Weak",
    RelevanceBand.IRRELEVANT: "Irrelevant",
}


class DashboardService:
    """Aggregate reads behind the overview screen."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _cached(
        self, name: str, compute: Callable[[], Awaitable[list[CategoryCount]]]
    ) -> list[CategoryCount]:
        """Serve a breakdown from cache, computing it on a miss.

        These count over the whole corpus, and no index makes that cheap: the
        by-source and by-occupation queries measure at roughly 600ms over
        200,000 communities however they are written or indexed, because the
        work is genuinely proportional to the corpus.

        They are also the figures that least need to be current. "How many
        communities came from Reddit" does not change meaningfully in a minute,
        and a dashboard that is a minute stale is worth far more than one that
        takes three seconds to open.

        A cache failure is a miss, not an error — the query still runs.
        """
        cached = await cache_get(f"dashboard:{name}")
        if cached is not None:
            try:
                return [CategoryCount.model_validate(row) for row in json.loads(cached)]
            except (ValueError, ValidationError):
                # A payload written by an older version of this code. Recompute
                # rather than fail, and let the write below replace it.
                logger.info(
                    "Discarded an unreadable dashboard cache entry",
                    extra={"panel": name},
                )

        computed = await compute()
        await cache_set(
            f"dashboard:{name}",
            json.dumps([row.model_dump(mode="json") for row in computed]),
            ttl_seconds=BREAKDOWN_TTL_SECONDS,
        )
        return computed

    async def _count(self, statement: Select[tuple[int]]) -> int:
        """Run a counting query and return the number, treating NULL as zero."""
        return int((await self.session.execute(statement)).scalar_one() or 0)

    async def stats(self) -> DashboardStats:
        """The headline counters (use case UC-02).

        Merged servers are excluded throughout. A community that was merged into
        another still has a row — kept so the merge can be undone — but counting
        it would double-count the community it was merged into.
        """
        live = DiscordServer.merged_into_id.is_(None)
        now = datetime.now(UTC)
        today = now.date()

        total = await self._count(select(func.count(DiscordServer.id)).where(live))

        # Counted per community, not per invite: a community with three expired
        # invites is one community, and counting invites would overstate it.
        valid = await self._count(
            select(func.count(func.distinct(DiscordInvite.server_id)))
            .join(DiscordServer, DiscordServer.id == DiscordInvite.server_id)
            .where(live, DiscordInvite.status == InviteStatus.VALID)
        )
        expired = await self._count(
            select(func.count(func.distinct(DiscordInvite.server_id)))
            .join(DiscordServer, DiscordServer.id == DiscordInvite.server_id)
            .where(live, DiscordInvite.status == InviteStatus.EXPIRED)
        )

        high = await self._count(
            select(func.count(DiscordServer.id)).where(
                live, DiscordServer.relevance_score >= HIGH_RELEVANCE
            )
        )

        found_today = await self._count(
            select(func.count(DiscordServer.id)).where(
                live, func.date(DiscordServer.first_discovered_at) == today
            )
        )
        found_this_week = await self._count(
            select(func.count(DiscordServer.id)).where(
                live, DiscordServer.first_discovered_at >= now - timedelta(days=7)
            )
        )

        running = await self._count(
            select(func.count(DiscoveryJob.id)).where(DiscoveryJob.status == JobStatus.RUNNING)
        )
        failed = await self._count(
            select(func.count(DiscoveryJob.id)).where(DiscoveryJob.status == JobStatus.FAILED)
        )

        countries = await self._count(
            select(func.count(func.distinct(DiscordServer.country))).where(
                live, DiscordServer.country.is_not(None)
            )
        )
        languages = await self._count(
            select(func.count(func.distinct(DiscordServer.language))).where(
                live, DiscordServer.language.is_not(None)
            )
        )

        return DashboardStats(
            total_servers=total,
            valid_invites=valid,
            expired_invites=expired,
            high_relevance_servers=high,
            servers_found_today=found_today,
            servers_found_this_week=found_this_week,
            running_jobs=running,
            failed_jobs=failed,
            countries=countries,
            languages=languages,
        )

    async def activity(self, days: int = 30) -> list[TimeSeriesPoint]:
        """Communities first discovered per day (use case UC-03).

        Days with no discoveries are returned as zero rather than omitted. A
        gap in a time series reads as missing data; a zero reads as a quiet day,
        which is what it is.
        """
        start = (datetime.now(UTC) - timedelta(days=days - 1)).date()
        # A range on the column itself, not date() applied to it. Wrapping the
        # column in a function makes the predicate unsargable, so the index is
        # ignored and the whole table is scanned — 46ms against 7.5ms over
        # 200k rows. The grouping still uses date(), which is fine: by then
        # the rows have already been narrowed.
        window_start = datetime.combine(start, time.min, tzinfo=UTC)

        rows = (
            await self.session.execute(
                select(
                    func.date(DiscordServer.first_discovered_at).label("day"),
                    func.count(DiscordServer.id),
                )
                .where(
                    DiscordServer.merged_into_id.is_(None),
                    DiscordServer.first_discovered_at >= window_start,
                )
                .group_by("day")
            )
        ).all()

        counted = {_as_date(day): int(count) for day, count in rows}
        return [
            TimeSeriesPoint(
                date=start + timedelta(days=offset),
                value=counted.get(start + timedelta(days=offset), 0),
            )
            for offset in range(days)
        ]

    async def by_occupation(self) -> list[CategoryCount]:
        """Cached; see _cached for why these are not computed per request."""
        return await self._cached("by-occupation", self._compute_by_occupation)

    async def _compute_by_occupation(self) -> list[CategoryCount]:
        """Communities per occupation (use case UC-04).

        A community linked to two occupations counts once under each: it is
        genuinely relevant to both, and splitting it would understate the
        smaller one.
        """
        rows = (
            await self.session.execute(
                select(Occupation.name, func.count(func.distinct(DiscordServer.id)))
                .join(ServerOccupation, ServerOccupation.occupation_id == Occupation.id)
                .join(DiscordServer, DiscordServer.id == ServerOccupation.server_id)
                .where(DiscordServer.merged_into_id.is_(None))
                .group_by(Occupation.name)
                .order_by(func.count(func.distinct(DiscordServer.id)).desc())
            )
        ).all()

        return _top_n([(str(name), int(count)) for name, count in rows])

    async def by_source(self) -> list[CategoryCount]:
        """Cached; see _cached for why these are not computed per request."""
        return await self._cached("by-source", self._compute_by_source)

    async def _compute_by_source(self) -> list[CategoryCount]:
        """Communities per source that found them (use case UC-05).

        Counted per community per source, so a community found by two sources
        appears under both — which is the point of the breakdown: it says which
        sources are earning their budget.
        """
        rows = (
            await self.session.execute(
                select(
                    ServerSource.source_type,
                    func.count(func.distinct(ServerSource.server_id)),
                )
                .join(DiscordServer, DiscordServer.id == ServerSource.server_id)
                .where(DiscordServer.merged_into_id.is_(None))
                .group_by(ServerSource.source_type)
                .order_by(func.count(func.distinct(ServerSource.server_id)).desc())
            )
        ).all()

        return _top_n(
            [(_humanise(str(source_type)), int(count)) for source_type, count in rows]
        )

    async def by_country(self) -> list[CategoryCount]:
        """Cached; see _cached for why these are not computed per request."""
        return await self._cached("by-country", self._compute_by_country)

    async def _compute_by_country(self) -> list[CategoryCount]:
        """Communities per inferred country (use case UC-06).

        Communities with no inferred country are omitted rather than grouped
        under "Unknown": country is inferred, and a large unknown bucket would
        dominate a chart that is meant to compare the countries that are known.
        """
        rows = (
            await self.session.execute(
                select(DiscordServer.country, func.count(DiscordServer.id))
                .where(
                    DiscordServer.merged_into_id.is_(None),
                    DiscordServer.country.is_not(None),
                )
                .group_by(DiscordServer.country)
                .order_by(func.count(DiscordServer.id).desc())
            )
        ).all()

        return _top_n([(str(country), int(count)) for country, count in rows])

    async def relevance_distribution(self) -> list[CategoryCount]:
        """Communities per relevance band (use case UC-07).

        Every band is returned, including empty ones. An absent "Excellent"
        column would read as a rendering problem rather than as the finding it
        is — that this corpus contains none.
        """
        band_expression = case(
            *[
                (
                    (DiscordServer.relevance_score >= low)
                    & (DiscordServer.relevance_score < high),
                    band.value,
                )
                for band, low, high in BAND_ORDER
            ],
            else_=RelevanceBand.IRRELEVANT.value,
        )

        rows = (
            await self.session.execute(
                select(band_expression.label("band"), func.count(DiscordServer.id))
                .where(DiscordServer.merged_into_id.is_(None))
                .group_by("band")
            )
        ).all()

        counted = {str(band): int(count) for band, count in rows}
        return [
            CategoryCount(label=BAND_LABELS[band], value=counted.get(band.value, 0))
            for band, _low, _high in BAND_ORDER
        ]


def _as_date(value: object) -> date:
    """Normalise whatever the driver returned for a date-truncated column."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _humanise(value: str) -> str:
    """Turn an enum value into a label a person reads."""
    return value.replace("_", " ").title()


def _top_n(rows: list[tuple[str, int]]) -> list[CategoryCount]:
    """Keep the largest slices and fold the rest into one.

    The remainder is summed rather than dropped, so the chart's total still
    matches the table's — a breakdown that silently loses rows is worse than no
    breakdown.
    """
    if len(rows) <= TOP_N:
        return [CategoryCount(label=label, value=value) for label, value in rows]

    head = rows[:TOP_N]
    remainder = sum(value for _label, value in rows[TOP_N:])

    return [
        *(CategoryCount(label=label, value=value) for label, value in head),
        CategoryCount(label="Other", value=remainder),
    ]
