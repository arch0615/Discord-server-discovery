#!/usr/bin/env python
"""Load fabricated sample communities, so an empty install can be looked at.

**Every community here is invented.** The names, member counts and invite codes
are made up, and the invite codes are deliberately not valid Discord invites —
nobody should be able to follow one anywhere. Source URLs point at
``.example``, which is reserved and resolves nowhere.

This exists for two reasons. A fresh install has an empty dashboard and an
empty table, so there is nothing to look at and no way to tell a working screen
from a broken one. And the end-to-end suite needs a corpus to filter, sort,
open and export, which it cannot produce for itself without live search quota.

Idempotent: it adds what is missing and leaves anything already present alone.

Usage::

    uv run python scripts/seed_demo.py
    uv run python scripts/seed_demo.py --clear   # remove them again
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select

from backend.core.database import dispose_engine, session_scope
from backend.core.enums import InviteStatus, ReviewStatus, SourceType
from backend.models.occupation import Occupation
from backend.models.server import (
    DiscordInvite,
    DiscordServer,
    ServerOccupation,
    ServerSource,
)

#: Invite codes are prefixed so a demo row is recognisable at a glance in the
#: database, and so --clear can find them without a separate marker column.
DEMO_PREFIX = "sample-"


@dataclass(frozen=True, slots=True)
class Sample:
    name: str
    description: str
    occupation: str
    country: str | None
    language: str
    members: int | None
    keyword_score: float
    ai_score: float | None
    relevance: float
    invite_status: InviteStatus
    review: ReviewStatus
    source: SourceType
    industry: str
    days_ago: int


SAMPLES: tuple[Sample, ...] = (
    Sample(
        "Fulfilment Centre Night Shift",
        "Invented sample community for warehouse staff on nights.",
        "Warehouse Worker",
        "United States",
        "English",
        48_231,
        86,
        95,
        95,
        InviteStatus.VALID,
        ReviewStatus.RELEVANT,
        SourceType.REDDIT,
        "Logistics",
        1,
    ),
    Sample(
        "Warehouse Workers Hub",
        "Invented sample community about shifts, pay and safety.",
        "Warehouse Worker",
        "United States",
        "English",
        12_480,
        78,
        84,
        82,
        InviteStatus.VALID,
        ReviewStatus.RELEVANT,
        SourceType.SEARCH_ENGINE,
        "Logistics",
        3,
    ),
    Sample(
        "Delivery Drivers United",
        "Invented sample community for parcel and route drivers.",
        "Material Handler",
        "United States",
        "English",
        8_900,
        71,
        80,
        78,
        InviteStatus.VALID,
        ReviewStatus.UNREVIEWED,
        SourceType.REDDIT,
        "Logistics",
        4,
    ),
    Sample(
        "Retail Floor Crew",
        "Invented sample community for shop-floor staff.",
        "Retail Sales Associate",
        "United States",
        "English",
        21_004,
        68,
        76,
        74,
        InviteStatus.VALID,
        ReviewStatus.MAYBE,
        SourceType.DIRECTORY,
        "Retail",
        6,
    ),
    Sample(
        "Nursing Assistants Together",
        "Invented sample community for certified nursing assistants.",
        "Nursing Assistant",
        "United States",
        "English",
        13_012,
        66,
        74,
        71,
        InviteStatus.VALID,
        ReviewStatus.RELEVANT,
        SourceType.REDDIT,
        "Healthcare",
        8,
    ),
    Sample(
        "Hotel Housekeeping UK",
        "Invented sample community for hotel housekeeping teams.",
        "Hotel Housekeeping Staff",
        "United Kingdom",
        "English",
        7_240,
        61,
        69,
        66,
        InviteStatus.EXPIRED,
        ReviewStatus.UNREVIEWED,
        SourceType.FORUM,
        "Hospitality",
        10,
    ),
    Sample(
        "Servers and Tips",
        "Invented sample community for restaurant front-of-house.",
        "Restaurant Server",
        "United States",
        "English",
        3_318,
        58,
        66,
        63,
        InviteStatus.VALID,
        ReviewStatus.UNREVIEWED,
        SourceType.SEARCH_ENGINE,
        "Hospitality",
        12,
    ),
    Sample(
        "Comunidad de Almacén",
        # Non-ASCII on purpose: it is what proves the CSV export's byte-order
        # mark is doing its job.
        "Comunidad de ejemplo para trabajadores de almacén.",
        "Warehouse Worker",
        "Mexico",
        "Spanish",
        2_410,
        55,
        63,
        61,
        InviteStatus.VALID,
        ReviewStatus.UNREVIEWED,
        SourceType.SEARCH_ENGINE,
        "Logistics",
        18,
    ),
    Sample(
        "Grocery Union Talk",
        "Invented sample community for grocery staff.",
        "Grocery Clerk",
        "Canada",
        "English",
        1_302,
        50,
        None,
        55,
        InviteStatus.UNKNOWN,
        ReviewStatus.UNREVIEWED,
        SourceType.REDDIT,
        "Retail",
        14,
    ),
    Sample(
        "Forklift Nation",
        "Invented sample community with no public member count.",
        "Material Handler",
        # No country and no member count: the screens have to show "not
        # known" rather than zero, and this is the row that proves it.
        None,
        "English",
        None,
        46,
        None,
        48,
        InviteStatus.VALID,
        ReviewStatus.UNREVIEWED,
        SourceType.WEBSITE,
        "Logistics",
        16,
    ),
    Sample(
        "Packaging Line Crew",
        "Invented sample community for packaging operatives.",
        "Packaging Worker",
        "United States",
        "English",
        890,
        41,
        None,
        44,
        InviteStatus.INVALID,
        ReviewStatus.IRRELEVANT,
        SourceType.DIRECTORY,
        "Manufacturing",
        20,
    ),
    Sample(
        "Parking Attendants",
        "Invented sample community, kept to show a low-scoring row.",
        "Parking Attendant",
        None,
        "English",
        310,
        35,
        None,
        39,
        InviteStatus.UNKNOWN,
        ReviewStatus.UNREVIEWED,
        SourceType.FORUM,
        "Transport",
        22,
    ),
)


async def load() -> int:
    """Insert any sample community that is not already present."""
    created = 0

    async with session_scope() as session:
        occupations = {
            name: identifier
            for identifier, name in (
                await session.execute(select(Occupation.id, Occupation.name))
            ).all()
        }
        if not occupations:
            print(
                "No occupations found. Run scripts/seed.py first.",
                file=sys.stderr,
            )
            return 1

        now = datetime.now(UTC)

        for index, sample in enumerate(SAMPLES):
            code = f"{DEMO_PREFIX}{index:02d}"

            existing = (
                await session.execute(
                    select(DiscordInvite).where(DiscordInvite.invite_code == code)
                )
            ).scalar_one_or_none()
            if existing is not None:
                continue

            discovered = now - timedelta(days=sample.days_ago)
            server = DiscordServer(
                name=sample.name,
                description=sample.description,
                # No guild id: these were never resolved against Discord,
                # because they do not exist.
                guild_id=None,
                member_count=sample.members,
                country=sample.country,
                language=sample.language,
                industry=sample.industry,
                keyword_score=sample.keyword_score,
                ai_relevance_score=sample.ai_score,
                ai_confidence=0.9 if sample.ai_score is not None else None,
                relevance_score=sample.relevance,
                review_status=sample.review,
                first_discovered_at=discovered,
                last_seen_at=discovered,
            )
            session.add(server)
            await session.flush()

            session.add(
                DiscordInvite(
                    server_id=server.id,
                    invite_code=code,
                    invite_url=f"https://discord.gg/{code}",
                    status=sample.invite_status,
                )
            )
            session.add(
                ServerSource(
                    server_id=server.id,
                    source_type=sample.source,
                    # .example is reserved and resolves nowhere.
                    source_url=f"https://sample.example/communities/{index}",
                    source_title=f"A listing that mentioned {sample.name}",
                )
            )

            occupation_id = occupations.get(sample.occupation)
            if occupation_id is not None:
                session.add(
                    ServerOccupation(
                        server_id=server.id,
                        occupation_id=occupation_id,
                        confidence=0.9,
                    )
                )

            created += 1

        await session.flush()

    print(f"Sample communities: {created} created, {len(SAMPLES) - created} already present.")
    return 0


async def clear() -> int:
    """Remove every sample community, and nothing else."""
    async with session_scope() as session:
        server_ids = (
            (
                await session.execute(
                    select(DiscordInvite.server_id).where(
                        DiscordInvite.invite_code.like(f"{DEMO_PREFIX}%")
                    )
                )
            )
            .scalars()
            .all()
        )

        if not server_ids:
            print("No sample communities found.")
            return 0

        # Children first: the foreign keys cascade on delete, but being
        # explicit means this does not depend on that staying true.
        for model in (ServerOccupation, ServerSource, DiscordInvite):
            await session.execute(delete(model).where(model.server_id.in_(server_ids)))
        await session.execute(delete(DiscordServer).where(DiscordServer.id.in_(server_ids)))

    print(f"Removed {len(server_ids)} sample communities.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--clear",
        action="store_true",
        help="Remove the sample communities instead of adding them.",
    )
    args = parser.parse_args()

    async def run() -> int:
        try:
            return await (clear() if args.clear else load())
        finally:
            await dispose_engine()

    return asyncio.run(run())


if __name__ == "__main__":
    raise SystemExit(main())
