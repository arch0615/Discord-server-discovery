"""Reference data for a new installation.

The occupation taxonomy comes from the specification (purpose and architecture,
sections 1 and 35). Seeding is idempotent: it adds what is missing and leaves
anything already present alone, so it is safe to run against a live database.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.logging import get_logger
from backend.models.occupation import Occupation
from backend.repositories.occupation import OccupationRepository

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
