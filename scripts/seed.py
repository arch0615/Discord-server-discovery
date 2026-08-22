#!/usr/bin/env python
"""Load reference data into the database.

Idempotent: run it on a fresh install or against a live database. It adds what
is missing and never modifies rows that already exist.

Usage::

    uv run python scripts/seed.py
"""

from __future__ import annotations

import asyncio

from backend.core.database import dispose_engine, session_scope
from backend.services.seed import seed_occupations


async def main() -> int:
    async with session_scope() as session:
        created, skipped = await seed_occupations(session)

    print(f"Occupations: {created} created, {skipped} already present.")
    await dispose_engine()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
