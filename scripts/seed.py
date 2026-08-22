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
from backend.services.seed import seed_keywords, seed_occupations


async def main() -> int:
    async with session_scope() as session:
        occ_created, occ_skipped = await seed_occupations(session)
        kw_created, kw_skipped = await seed_keywords(session)

    print(f"Occupations: {occ_created} created, {occ_skipped} already present.")
    print(f"Keywords:    {kw_created} created, {kw_skipped} already present.")
    await dispose_engine()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
