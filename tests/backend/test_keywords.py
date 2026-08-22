"""Keyword endpoints (use cases UC-06, UC-07)."""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.services.seed import seed_keywords, seed_occupations
from backend.services.seed_keywords import KEYWORD_LIBRARY


async def _occupation(client: AsyncClient, name: str = "Warehouse Worker") -> int:
    response = await client.post(
        "/api/occupations", json={"name": name, "category": "Logistics"}
    )
    return int(response.json()["id"])


# ---------------------------------------------------------------------------
# Normalisation and uniqueness
# ---------------------------------------------------------------------------


async def test_keyword_is_stored_normalised(admin_client: AsyncClient) -> None:
    occupation_id = await _occupation(admin_client)

    response = await admin_client.post(
        "/api/keywords",
        json={"occupation_id": occupation_id, "keyword": "  Fulfillment   CENTER "},
    )

    assert response.status_code == 201
    assert response.json()["keyword"] == "fulfillment center"


async def test_duplicate_keyword_is_a_conflict(admin_client: AsyncClient) -> None:
    occupation_id = await _occupation(admin_client)
    payload = {"occupation_id": occupation_id, "keyword": "forklift"}
    await admin_client.post("/api/keywords", json=payload)

    duplicate = await admin_client.post(
        "/api/keywords", json={**payload, "keyword": "  FORKLIFT  "}
    )

    assert duplicate.status_code == 409


async def test_the_same_term_may_exist_under_a_different_type(
    admin_client: AsyncClient,
) -> None:
    """'amazon' is both a company and a related term; both are legitimate."""
    occupation_id = await _occupation(admin_client)
    base = {"occupation_id": occupation_id, "keyword": "amazon"}

    first = await admin_client.post("/api/keywords", json={**base, "keyword_type": "company"})
    second = await admin_client.post("/api/keywords", json={**base, "keyword_type": "related"})

    assert first.status_code == 201
    assert second.status_code == 201


async def test_keyword_for_unknown_occupation_is_404(
    admin_client: AsyncClient,
) -> None:
    response = await admin_client.post(
        "/api/keywords", json={"occupation_id": 999999, "keyword": "x"}
    )

    assert response.status_code == 404


async def test_priority_is_bounded(admin_client: AsyncClient) -> None:
    occupation_id = await _occupation(admin_client)

    too_high = await admin_client.post(
        "/api/keywords",
        json={"occupation_id": occupation_id, "keyword": "x", "priority": 11},
    )

    assert too_high.status_code == 422


# ---------------------------------------------------------------------------
# Bulk paste (use case UC-07)
# ---------------------------------------------------------------------------


async def test_bulk_add_deduplicates_within_the_payload(
    admin_client: AsyncClient,
) -> None:
    occupation_id = await _occupation(admin_client)

    response = await admin_client.post(
        "/api/keywords/bulk",
        json={
            "occupation_id": occupation_id,
            "keywords": ["Amazon", "amazon", "  AMAZON ", "UPS"],
            "keyword_type": "company",
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["created"] == 2
    assert {row["keyword"] for row in body["keywords"]} == {"amazon", "ups"}


async def test_bulk_add_skips_what_is_already_stored_instead_of_failing(
    admin_client: AsyncClient,
) -> None:
    """Pasting a list that overlaps an existing one should succeed."""
    occupation_id = await _occupation(admin_client)
    await admin_client.post(
        "/api/keywords/bulk",
        json={
            "occupation_id": occupation_id,
            "keywords": ["forklift", "picker"],
            "keyword_type": "related",
        },
    )

    second = await admin_client.post(
        "/api/keywords/bulk",
        json={
            "occupation_id": occupation_id,
            "keywords": ["forklift", "picker", "packer"],
            "keyword_type": "related",
        },
    )

    assert second.status_code == 201
    body = second.json()
    assert body["created"] == 1
    assert body["skipped_duplicates"] == 2


async def test_bulk_add_is_capped(admin_client: AsyncClient) -> None:
    occupation_id = await _occupation(admin_client)

    response = await admin_client.post(
        "/api/keywords/bulk",
        json={
            "occupation_id": occupation_id,
            "keywords": [f"kw{index}" for index in range(501)],
        },
    )

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# Listing and filtering
# ---------------------------------------------------------------------------


async def test_list_is_paginated_and_reports_the_total(
    admin_client: AsyncClient,
) -> None:
    occupation_id = await _occupation(admin_client)
    await admin_client.post(
        "/api/keywords/bulk",
        json={
            "occupation_id": occupation_id,
            "keywords": [f"term {index}" for index in range(12)],
        },
    )

    page = await admin_client.get("/api/keywords", params={"page_size": 5})

    body = page.json()
    assert body["total"] == 12
    assert body["pages"] == 3
    assert len(body["items"]) == 5


async def test_filter_by_occupation_and_type(admin_client: AsyncClient) -> None:
    warehouse = await _occupation(admin_client, "Warehouse Worker")
    retail = await _occupation(admin_client, "Retail Sales Associate")
    await admin_client.post(
        "/api/keywords",
        json={"occupation_id": warehouse, "keyword": "forklift", "keyword_type": "related"},
    )
    await admin_client.post(
        "/api/keywords",
        json={"occupation_id": warehouse, "keyword": "amazon", "keyword_type": "company"},
    )
    await admin_client.post(
        "/api/keywords",
        json={"occupation_id": retail, "keyword": "walmart", "keyword_type": "company"},
    )

    by_occupation = (
        await admin_client.get("/api/keywords", params={"occupation_id": warehouse})
    ).json()
    by_type = (
        await admin_client.get("/api/keywords", params={"keyword_type": "company"})
    ).json()

    assert by_occupation["total"] == 2
    assert by_type["total"] == 2
    assert {row["keyword"] for row in by_type["items"]} == {"amazon", "walmart"}


async def test_search_matches_partial_text(admin_client: AsyncClient) -> None:
    occupation_id = await _occupation(admin_client)
    await admin_client.post(
        "/api/keywords/bulk",
        json={
            "occupation_id": occupation_id,
            "keywords": ["fulfillment center", "distribution center", "forklift"],
        },
    )

    response = await admin_client.get("/api/keywords", params={"search": "center"})

    assert response.json()["total"] == 2


async def test_list_carries_the_occupation_name(admin_client: AsyncClient) -> None:
    """The keywords table always shows it, so it must not need a second call."""
    occupation_id = await _occupation(admin_client)
    await admin_client.post(
        "/api/keywords", json={"occupation_id": occupation_id, "keyword": "forklift"}
    )

    row = (await admin_client.get("/api/keywords")).json()["items"][0]

    assert row["occupation_name"] == "Warehouse Worker"


# ---------------------------------------------------------------------------
# Update and delete
# ---------------------------------------------------------------------------


async def test_update_changes_priority_and_active(admin_client: AsyncClient) -> None:
    occupation_id = await _occupation(admin_client)
    created = (
        await admin_client.post(
            "/api/keywords", json={"occupation_id": occupation_id, "keyword": "forklift"}
        )
    ).json()

    updated = await admin_client.patch(
        f"/api/keywords/{created['id']}", json={"priority": 9, "active": False}
    )

    assert updated.status_code == 200
    assert updated.json()["priority"] == 9
    assert updated.json()["active"] is False


async def test_renaming_onto_an_existing_keyword_is_rejected(
    admin_client: AsyncClient,
) -> None:
    occupation_id = await _occupation(admin_client)
    await admin_client.post(
        "/api/keywords", json={"occupation_id": occupation_id, "keyword": "forklift"}
    )
    second = (
        await admin_client.post(
            "/api/keywords", json={"occupation_id": occupation_id, "keyword": "picker"}
        )
    ).json()

    clash = await admin_client.patch(
        f"/api/keywords/{second['id']}", json={"keyword": "forklift"}
    )

    assert clash.status_code == 409


async def test_delete_removes_the_keyword(admin_client: AsyncClient) -> None:
    occupation_id = await _occupation(admin_client)
    created = (
        await admin_client.post(
            "/api/keywords", json={"occupation_id": occupation_id, "keyword": "forklift"}
        )
    ).json()

    deleted = await admin_client.delete(f"/api/keywords/{created['id']}")

    assert deleted.status_code == 204
    assert (await admin_client.get("/api/keywords")).json()["total"] == 0


async def test_inactive_keywords_can_be_filtered_out(admin_client: AsyncClient) -> None:
    occupation_id = await _occupation(admin_client)
    created = (
        await admin_client.post(
            "/api/keywords", json={"occupation_id": occupation_id, "keyword": "forklift"}
        )
    ).json()
    await admin_client.patch(f"/api/keywords/{created['id']}", json={"active": False})

    everything = (await admin_client.get("/api/keywords")).json()
    only_active = (
        await admin_client.get("/api/keywords", params={"active_only": True})
    ).json()

    assert everything["total"] == 1
    assert only_active["total"] == 0


# ---------------------------------------------------------------------------
# Seed library
# ---------------------------------------------------------------------------


async def test_keyword_seed_covers_every_occupation(db_session: AsyncSession) -> None:
    await seed_occupations(db_session)

    created, _ = await seed_keywords(db_session)

    assert created > 0
    # Every occupation in the library must exist in the occupation seed, or its
    # keywords are silently dropped.
    from sqlalchemy import select

    from backend.models.occupation import Occupation

    names = set((await db_session.execute(select(Occupation.name))).scalars().all())
    assert set(KEYWORD_LIBRARY) <= names


async def test_keyword_seed_is_idempotent(db_session: AsyncSession) -> None:
    await seed_occupations(db_session)
    first_created, _ = await seed_keywords(db_session)

    second_created, second_skipped = await seed_keywords(db_session)

    assert second_created == 0
    assert second_skipped == first_created


async def test_keyword_seed_reloads_a_deleted_term(db_session: AsyncSession) -> None:
    """Re-running the seed restores the library, which is what it is for."""
    from sqlalchemy import delete, func, select

    from backend.models.occupation import Keyword

    await seed_occupations(db_session)
    await seed_keywords(db_session)
    before = (
        await db_session.execute(
            select(func.count()).select_from(Keyword).where(Keyword.keyword == "forklift")
        )
    ).scalar_one()
    assert before > 0

    await db_session.execute(delete(Keyword).where(Keyword.keyword == "forklift"))
    await db_session.flush()

    created, _ = await seed_keywords(db_session)

    after = (
        await db_session.execute(
            select(func.count()).select_from(Keyword).where(Keyword.keyword == "forklift")
        )
    ).scalar_one()
    assert created == before
    assert after == before


async def test_keyword_seed_leaves_a_deactivated_term_deactivated(
    db_session: AsyncSession,
) -> None:
    """Deactivating is how a term is retired without the seed undoing it."""
    from sqlalchemy import select

    from backend.models.occupation import Keyword

    await seed_occupations(db_session)
    await seed_keywords(db_session)
    keyword = (
        await db_session.execute(select(Keyword).where(Keyword.keyword == "forklift").limit(1))
    ).scalar_one()
    keyword.active = False
    await db_session.flush()

    await seed_keywords(db_session)
    await db_session.refresh(keyword)

    assert keyword.active is False
