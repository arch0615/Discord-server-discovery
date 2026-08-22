"""Occupation endpoints (use cases UC-03 to UC-05)."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import KeywordType
from backend.models.occupation import Keyword, Occupation
from backend.models.server import DiscordServer, ServerOccupation
from backend.services.seed import SEED_OCCUPATIONS, seed_occupations

CREATE = {
    "name": "Forklift Operator",
    "category": "Logistics",
    "description": "Operates powered industrial trucks.",
    "active": True,
}


# ---------------------------------------------------------------------------
# Access control
# ---------------------------------------------------------------------------


async def test_listing_requires_a_session(api_client: AsyncClient) -> None:
    assert (await api_client.get("/api/occupations")).status_code == 401


async def test_creating_requires_a_session(api_client: AsyncClient) -> None:
    assert (await api_client.post("/api/occupations", json=CREATE)).status_code == 401


async def test_a_viewer_cannot_create(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    from backend.core.config import get_settings
    from backend.core.security import TokenType, create_token, hash_password
    from backend.models.user import User, UserRole

    viewer = User(
        email="viewer@test.local", password_hash=hash_password("x" * 16), role=UserRole.VIEWER
    )
    db_session.add(viewer)
    await db_session.flush()

    settings = get_settings()
    api_client.cookies.set(
        settings.auth_cookie_name,
        create_token(viewer.id, token_type=TokenType.ACCESS, settings=settings),
    )

    assert (await api_client.post("/api/occupations", json=CREATE)).status_code == 403


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


async def test_create_and_read_back(admin_client: AsyncClient) -> None:
    created = await admin_client.post("/api/occupations", json=CREATE)

    assert created.status_code == 201
    body = created.json()
    assert body["name"] == CREATE["name"]
    assert body["active"] is True
    assert body["keyword_count"] == 0
    assert body["server_count"] == 0
    assert body["average_relevance"] is None

    fetched = await admin_client.get(f"/api/occupations/{body['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["name"] == CREATE["name"]


async def test_duplicate_name_is_a_conflict_not_a_database_error(
    admin_client: AsyncClient,
) -> None:
    await admin_client.post("/api/occupations", json=CREATE)

    duplicate = await admin_client.post("/api/occupations", json=CREATE)

    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "conflict"


async def test_partial_update_leaves_other_fields_alone(
    admin_client: AsyncClient,
) -> None:
    created = (await admin_client.post("/api/occupations", json=CREATE)).json()

    updated = await admin_client.patch(
        f"/api/occupations/{created['id']}", json={"category": "Warehouse"}
    )

    assert updated.status_code == 200
    body = updated.json()
    assert body["category"] == "Warehouse"
    # Untouched fields survive.
    assert body["name"] == CREATE["name"]
    assert body["description"] == CREATE["description"]


async def test_renaming_onto_an_existing_name_is_rejected(
    admin_client: AsyncClient,
) -> None:
    first = (await admin_client.post("/api/occupations", json=CREATE)).json()
    await admin_client.post(
        "/api/occupations", json={**CREATE, "name": "Picker"}
    )

    clash = await admin_client.patch(
        f"/api/occupations/{first['id']}", json={"name": "Picker"}
    )

    assert clash.status_code == 409


async def test_renaming_to_its_own_name_is_allowed(admin_client: AsyncClient) -> None:
    created = (await admin_client.post("/api/occupations", json=CREATE)).json()

    same = await admin_client.patch(
        f"/api/occupations/{created['id']}", json={"name": CREATE["name"]}
    )

    assert same.status_code == 200


async def test_unknown_occupation_returns_404(admin_client: AsyncClient) -> None:
    response = await admin_client.get("/api/occupations/999999")

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


async def test_unknown_field_in_payload_is_rejected(admin_client: AsyncClient) -> None:
    response = await admin_client.post(
        "/api/occupations", json={**CREATE, "catgory": "typo"}
    )

    assert response.status_code == 422


async def test_blank_name_is_rejected(admin_client: AsyncClient) -> None:
    response = await admin_client.post(
        "/api/occupations", json={**CREATE, "name": "   "}
    )

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# Deactivation preserves history (use case UC-05)
# ---------------------------------------------------------------------------


async def test_deactivating_keeps_the_record_and_its_keywords(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    created = (await admin_client.post("/api/occupations", json=CREATE)).json()
    db_session.add(
        Keyword(
            occupation_id=created["id"],
            keyword="forklift",
            keyword_type=KeywordType.RELATED,
        )
    )
    await db_session.flush()

    deactivated = await admin_client.patch(
        f"/api/occupations/{created['id']}", json={"active": False}
    )

    assert deactivated.status_code == 200
    assert deactivated.json()["active"] is False
    # The record and its keywords survive; only automated discovery stops.
    assert deactivated.json()["keyword_count"] == 1
    still_there = await admin_client.get(f"/api/occupations/{created['id']}")
    assert still_there.status_code == 200
    assert still_there.json()["keyword_count"] == 1


async def test_active_only_filter_excludes_deactivated_occupations(
    admin_client: AsyncClient,
) -> None:
    active = (await admin_client.post("/api/occupations", json=CREATE)).json()
    retired = (
        await admin_client.post(
            "/api/occupations", json={**CREATE, "name": "Retired Role", "active": False}
        )
    ).json()

    everything = (await admin_client.get("/api/occupations")).json()
    only_active = (
        await admin_client.get("/api/occupations", params={"active_only": True})
    ).json()

    names_all = {row["name"] for row in everything}
    names_active = {row["name"] for row in only_active}
    assert active["name"] in names_all
    assert retired["name"] in names_all
    assert retired["name"] not in names_active


async def test_delete_removes_the_occupation(admin_client: AsyncClient) -> None:
    created = (await admin_client.post("/api/occupations", json=CREATE)).json()

    deleted = await admin_client.delete(f"/api/occupations/{created['id']}")

    assert deleted.status_code == 204
    assert (await admin_client.get(f"/api/occupations/{created['id']}")).status_code == 404


# ---------------------------------------------------------------------------
# Aggregates
# ---------------------------------------------------------------------------


async def test_single_item_responses_carry_the_same_aggregates_as_the_list(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """A detail or update response must not report zeros the list would not."""
    created = (await admin_client.post("/api/occupations", json=CREATE)).json()
    db_session.add(Keyword(occupation_id=created["id"], keyword="forklift"))
    await db_session.flush()

    detail = (await admin_client.get(f"/api/occupations/{created['id']}")).json()
    rows = (await admin_client.get("/api/occupations")).json()
    from_list = next(row for row in rows if row["id"] == created["id"])

    assert detail["keyword_count"] == from_list["keyword_count"] == 1


async def test_list_reports_keyword_and_server_aggregates(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    created = (await admin_client.post("/api/occupations", json=CREATE)).json()
    db_session.add_all(
        [
            Keyword(occupation_id=created["id"], keyword="forklift"),
            Keyword(occupation_id=created["id"], keyword="pallet jack"),
        ]
    )
    server = DiscordServer(name="Forklift Nation", relevance_score=80, keyword_score=70)
    db_session.add(server)
    await db_session.flush()
    db_session.add(
        ServerOccupation(
            server_id=server.id, occupation_id=created["id"], confidence=0.9
        )
    )
    await db_session.flush()

    rows = (await admin_client.get("/api/occupations")).json()
    row = next(entry for entry in rows if entry["id"] == created["id"])

    assert row["keyword_count"] == 2
    assert row["server_count"] == 1
    assert row["average_relevance"] == pytest.approx(80.0)


async def test_average_relevance_is_null_when_nothing_matched(
    admin_client: AsyncClient,
) -> None:
    created = (await admin_client.post("/api/occupations", json=CREATE)).json()

    rows = (await admin_client.get("/api/occupations")).json()
    row = next(entry for entry in rows if entry["id"] == created["id"])

    # Null, not zero: no matches is not the same as matches averaging zero.
    assert row["average_relevance"] is None


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------


async def test_seed_creates_the_specified_taxonomy(db_session: AsyncSession) -> None:
    created, skipped = await seed_occupations(db_session)

    assert created == len(SEED_OCCUPATIONS) == 13
    assert skipped == 0


async def test_seed_is_idempotent(db_session: AsyncSession) -> None:
    await seed_occupations(db_session)

    created, skipped = await seed_occupations(db_session)

    assert created == 0
    assert skipped == len(SEED_OCCUPATIONS)


async def test_seed_does_not_overwrite_operator_changes(
    db_session: AsyncSession,
) -> None:
    """An operator may have deactivated a seeded occupation deliberately."""
    await seed_occupations(db_session)
    from sqlalchemy import select

    occupation = (
        await db_session.execute(
            select(Occupation).where(Occupation.name == "Warehouse Worker")
        )
    ).scalar_one()
    occupation.active = False
    await db_session.flush()

    await seed_occupations(db_session)
    await db_session.refresh(occupation)

    assert occupation.active is False
