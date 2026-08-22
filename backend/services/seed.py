"""Reference data for a new installation.

The occupation taxonomy comes from the specification (purpose and architecture,
sections 1 and 35). Seeding is idempotent: it adds what is missing and leaves
anything already present alone, so it is safe to run against a live database.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import KeywordType
from backend.core.logging import get_logger
from backend.models.occupation import Keyword, Occupation
from backend.repositories.keyword import KeywordRepository
from backend.repositories.occupation import OccupationRepository
from backend.services.seed_keywords import (
    COMMUNITY_KEYWORDS,
    DISCORD_KEYWORDS,
    KEYWORD_LIBRARY,
)

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class SeedOccupation:
    name: str
    category: str
    description: str


#: The thirteen target occupations, grouped by the taxonomy in specification
#: section 35.
SEED_OCCUPATIONS: tuple[SeedOccupation, ...] = (
    # --- Retail ---
    SeedOccupation(
        "Retail Sales Associate",
        "Retail",
        "Store floor staff serving customers and handling merchandise.",
    ),
    SeedOccupation(
        "Cashier",
        "Retail",
        "Checkout and point-of-sale staff across retail and grocery.",
    ),
    SeedOccupation(
        "Grocery Clerk",
        "Retail",
        "Supermarket floor, deli, and department staff.",
    ),
    SeedOccupation(
        "Stock Clerk",
        "Retail",
        "Back-of-house stocking, replenishment, and inventory staff.",
    ),
    # --- Logistics ---
    SeedOccupation(
        "Warehouse Worker",
        "Logistics",
        "Distribution and fulfilment centre staff: picking, packing, shipping.",
    ),
    SeedOccupation(
        "Material Handler",
        "Logistics",
        "Movement of goods within a facility, including forklift operation.",
    ),
    # --- Manufacturing ---
    SeedOccupation(
        "Packaging Worker",
        "Manufacturing",
        "Production-line packaging and labelling staff.",
    ),
    SeedOccupation(
        "Production Worker",
        "Manufacturing",
        "Assembly, machine operation, and production-line staff.",
    ),
    # --- Healthcare support ---
    SeedOccupation(
        "Nursing Assistant",
        "Healthcare",
        "Certified nursing assistants and patient care technicians.",
    ),
    SeedOccupation(
        "Home Health Aide",
        "Healthcare",
        "In-home personal care and caregiving staff.",
    ),
    # --- Hospitality ---
    SeedOccupation(
        "Restaurant Server",
        "Hospitality",
        "Waiting staff, bartenders, and front-of-house restaurant workers.",
    ),
    SeedOccupation(
        "Hotel Housekeeping Staff",
        "Hospitality",
        "Room attendants and housekeeping staff in hotels.",
    ),
    SeedOccupation(
        "Parking Attendant",
        "Hospitality",
        "Parking and valet attendants.",
    ),
)


async def seed_occupations(session: AsyncSession) -> tuple[int, int]:
    """Insert any missing seed occupations.

    Returns (created, skipped). Existing rows are never modified — an operator
    may have renamed or deactivated one deliberately.
    """
    repo = OccupationRepository(session)
    created = 0
    skipped = 0

    for entry in SEED_OCCUPATIONS:
        if await repo.get_by_name(entry.name) is not None:
            skipped += 1
            continue

        await repo.add(
            Occupation(
                name=entry.name,
                category=entry.category,
                description=entry.description,
                active=True,
            )
        )
        created += 1

    logger.info("Seeded occupations", extra={"created": created, "skipped": skipped})
    return created, skipped


async def seed_keywords(session: AsyncSession) -> tuple[int, int]:
    """Attach the starter keyword library to seeded occupations.

    Returns (created, skipped).

    This restores the full library: a term deleted from an occupation is
    re-created on the next run. That is deliberate — the script is run by an
    operator on purpose, not automatically, and "reload the reference library"
    is what they are asking for. To retire a term permanently, deactivate it
    instead of deleting it; the seed leaves existing rows untouched, including
    inactive ones.

    Occupations that are absent are skipped rather than created, so this stays
    a keyword seed and does not quietly resurrect a deleted occupation.
    """
    occupations = OccupationRepository(session)
    keywords = KeywordRepository(session)
    created = 0
    skipped = 0

    for occupation_name, groups in KEYWORD_LIBRARY.items():
        occupation = await occupations.get_by_name(occupation_name)
        if occupation is None:
            continue

        # Community and Discord terms apply to every occupation: they are what
        # turn an occupation term into a community search.
        full_groups: dict[KeywordType, tuple[str, ...]] = {
            **groups,
            KeywordType.COMMUNITY: COMMUNITY_KEYWORDS,
            KeywordType.DISCORD: DISCORD_KEYWORDS,
        }

        for keyword_type, terms in full_groups.items():
            existing = await keywords.existing_texts(occupation.id, keyword_type)

            for term in terms:
                normalised = " ".join(term.split()).lower()
                if normalised in existing:
                    skipped += 1
                    continue

                session.add(
                    Keyword(
                        occupation_id=occupation.id,
                        keyword=normalised,
                        keyword_type=keyword_type,
                        priority=_priority_for(keyword_type),
                        active=True,
                    )
                )
                existing.add(normalised)
                created += 1

    await session.flush()
    logger.info("Seeded keywords", extra={"created": created, "skipped": skipped})
    return created, skipped


def _priority_for(keyword_type: KeywordType) -> int:
    """Default priority by keyword role.

    Occupation terms carry the search; company and community terms qualify it.
    Query generation uses priority to decide which combinations to spend a
    limited query budget on.
    """
    return {
        KeywordType.PRIMARY: 9,
        KeywordType.RELATED: 7,
        KeywordType.COMPANY: 6,
        KeywordType.INDUSTRY: 5,
        KeywordType.GEOGRAPHIC: 4,
        KeywordType.COMMUNITY: 3,
        KeywordType.DISCORD: 2,
    }.get(keyword_type, 5)
