"""CSV and JSON exports (use cases UC-34 to UC-37)."""

from __future__ import annotations

import csv
import io
import json

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import InviteStatus, ReviewStatus, SourceType
from backend.schemas.export import EXPORT_COLUMNS
from backend.services import export as export_service
from tests.backend.test_servers_api import _server


def _rows(body: bytes) -> list[dict[str, str]]:
    """Parse an exported CSV the way a spreadsheet would."""
    text = body.decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


# ---------------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------------


async def test_exporting_requires_a_session(api_client: AsyncClient) -> None:
    assert (await api_client.get("/api/exports/servers")).status_code == 401


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------


async def test_csv_carries_every_declared_column(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session, name="Warehouse Hub")

    response = await admin_client.get("/api/exports/servers")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    rows = _rows(response.content)
    assert list(rows[0]) == list(EXPORT_COLUMNS)
    assert rows[0]["name"] == "Warehouse Hub"


async def test_csv_leads_with_a_byte_order_mark(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """Without it Excel reads UTF-8 as the system code page and mangles names."""
    await _server(db_session, name="Almacén Küche 倉庫")

    response = await admin_client.get("/api/exports/servers")

    assert response.content.startswith(b"\xef\xbb\xbf")
    assert _rows(response.content)[0]["name"] == "Almacén Küche 倉庫"


async def test_an_unknown_member_count_exports_as_empty_not_zero(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """Nothing publicly available is not the same fact as zero (use case UC-31)."""
    await _server(db_session, name="Private", member_count=None)

    assert (
        _rows((await admin_client.get("/api/exports/servers")).content)[0]["member_count"]
        == ""
    )


async def test_occupations_are_joined_into_one_cell(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    from backend.models.occupation import Occupation
    from backend.models.server import ServerOccupation

    server = await _server(db_session, name="Multi")
    for name in ("Warehouse Worker", "Delivery Driver"):
        occupation = Occupation(name=name, category="Logistics")
        db_session.add(occupation)
        await db_session.flush()
        db_session.add(ServerOccupation(server_id=server.id, occupation_id=occupation.id))
    await db_session.flush()

    cell = _rows((await admin_client.get("/api/exports/servers")).content)[0]["occupations"]
    assert set(cell.split("; ")) == {"Warehouse Worker", "Delivery Driver"}


# ---------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------


async def test_json_wraps_rows_in_a_dated_envelope(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session, name="Warehouse Hub")
    await _server(db_session, name="Depot Crew")

    response = await admin_client.get("/api/exports/servers", params={"format": "json"})

    assert response.status_code == 200
    body = json.loads(response.content)
    assert body["export"]["count"] == 2
    assert body["export"]["columns"] == list(EXPORT_COLUMNS)
    assert body["export"]["generated_at"]
    assert {row["name"] for row in body["servers"]} == {"Warehouse Hub", "Depot Crew"}


async def test_json_is_valid_across_a_batch_boundary(
    admin_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The comma between rows is written per row, so batching must not break it."""
    monkeypatch.setattr(export_service, "BATCH_SIZE", 2)
    for index in range(5):
        await _server(db_session, name=f"Server {index}", relevance=90 - index)

    body = json.loads(
        (await admin_client.get("/api/exports/servers", params={"format": "json"})).content
    )

    assert len(body["servers"]) == 5


async def test_json_keeps_a_null_score_null(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """A skipped AI stage is absent, not zero (docs/CONVENTIONS.md section 7)."""
    await _server(db_session, name="Unscored")

    body = json.loads(
        (await admin_client.get("/api/exports/servers", params={"format": "json"})).content
    )

    assert body["servers"][0]["ai_relevance_score"] is None
    assert body["servers"][0]["ai_confidence"] is None


# ---------------------------------------------------------------------------
# Selection and filtering (use cases UC-36, UC-37)
# ---------------------------------------------------------------------------


async def test_a_selection_exports_exactly_those_communities(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    wanted = await _server(db_session, name="Wanted")
    await _server(db_session, name="Not wanted")

    rows = _rows(
        (await admin_client.get("/api/exports/servers", params={"ids": [wanted.id]})).content
    )

    assert [row["name"] for row in rows] == ["Wanted"]


async def test_a_filter_exports_what_the_list_would_show(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session, name="Strong", relevance=92)
    await _server(db_session, name="Weak", relevance=41)

    rows = _rows(
        (await admin_client.get("/api/exports/servers", params={"min_relevance": 60})).content
    )

    assert [row["name"] for row in rows] == ["Strong"]


async def test_the_export_keeps_the_list_ordering(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session, name="Middle", relevance=70)
    await _server(db_session, name="Top", relevance=95)
    await _server(db_session, name="Bottom", relevance=45)

    rows = _rows((await admin_client.get("/api/exports/servers")).content)

    assert [row["name"] for row in rows] == ["Top", "Middle", "Bottom"]


async def test_ordering_survives_a_batch_boundary(
    admin_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Offset paging is only safe because the sort has an id tiebreaker."""
    monkeypatch.setattr(export_service, "BATCH_SIZE", 2)
    for index in range(6):
        await _server(db_session, name=f"Server {index}", relevance=90 - index)

    rows = _rows((await admin_client.get("/api/exports/servers")).content)

    assert [row["name"] for row in rows] == [f"Server {index}" for index in range(6)]


async def test_a_selection_and_a_filter_intersect(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """Selecting rows then narrowing must not resurrect a filtered-out row."""
    strong = await _server(db_session, name="Strong", relevance=92)
    weak = await _server(db_session, name="Weak", relevance=41)

    rows = _rows(
        (
            await admin_client.get(
                "/api/exports/servers",
                params={"ids": [strong.id, weak.id], "min_relevance": 60},
            )
        ).content
    )

    assert [row["name"] for row in rows] == ["Strong"]


# ---------------------------------------------------------------------------
# Limits
# ---------------------------------------------------------------------------


async def test_an_empty_export_is_refused_rather_than_delivered_empty(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """A zero-row file downloads as a success and reads as 'nothing found'."""
    await _server(db_session, name="Strong", relevance=92)

    response = await admin_client.get("/api/exports/servers", params={"min_relevance": 99})

    assert response.status_code == 409
    assert "Nothing matches" in response.json()["detail"]


async def test_an_oversized_export_is_refused_rather_than_truncated(
    admin_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file that stops at a limit looks complete to whoever opens it."""
    monkeypatch.setattr(export_service, "MAX_EXPORT_ROWS", 2)
    for index in range(3):
        await _server(db_session, name=f"Server {index}")

    response = await admin_client.get("/api/exports/servers")

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "3 rows" in detail
    assert "Narrow the filter" in detail


async def test_an_empty_selection_is_rejected(admin_client: AsyncClient) -> None:
    response = await admin_client.get("/api/exports/servers", params={"ids": []})
    assert response.status_code in {409, 422}


async def test_a_selection_above_the_url_limit_is_rejected(
    admin_client: AsyncClient,
) -> None:
    response = await admin_client.get(
        "/api/exports/servers", params={"ids": list(range(1, 502))}
    )

    assert response.status_code == 422
    assert "Export by filter instead" in response.json()["detail"]


# ---------------------------------------------------------------------------
# Response shape
# ---------------------------------------------------------------------------


async def test_the_response_names_the_file_and_its_row_count(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session, name="Warehouse Hub")

    response = await admin_client.get("/api/exports/servers")

    assert response.headers["x-export-rows"] == "1"
    assert 'filename="servers-' in response.headers["content-disposition"]
    assert response.headers["content-disposition"].endswith('.csv"')
    # An export is a point-in-time extract; a cached one serves stale findings.
    assert response.headers["cache-control"] == "no-store"


async def test_the_columns_endpoint_describes_an_export(
    admin_client: AsyncClient,
) -> None:
    body = (await admin_client.get("/api/exports/columns")).json()

    assert body["columns"] == list(EXPORT_COLUMNS)
    assert body["max_rows"] == export_service.MAX_EXPORT_ROWS


async def test_review_state_and_invite_state_are_exported(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(
        db_session,
        name="Approved",
        invites=(("livecode", InviteStatus.VALID),),
        sources=(SourceType.REDDIT,),
    )

    row = _rows((await admin_client.get("/api/exports/servers")).content)[0]

    assert row["invite_status"] == InviteStatus.VALID.value
    assert row["review_status"] == ReviewStatus.UNREVIEWED.value
    assert row["primary_invite_url"] == "https://discord.gg/livecode"
    assert row["primary_source"] == SourceType.REDDIT.value


async def test_the_stream_really_batches(db_session: AsyncSession) -> None:
    """Guards the batching tests above, which would pass on a single batch."""
    from backend.repositories.server import ServerRepository
    from backend.schemas.server import ServerFilters

    for index in range(5):
        await _server(db_session, name=f"Server {index}", relevance=90 - index)

    repo = ServerRepository(db_session)
    statement = repo.filtered_query(ServerFilters())
    sizes = [len(batch) async for batch in repo.stream(statement, batch_size=2)]

    assert sizes == [2, 2, 1]


async def test_streaming_leaves_the_session_usable(
    admin_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Expunging a batch must not detach the session's other rows."""
    monkeypatch.setattr(export_service, "BATCH_SIZE", 1)
    for index in range(3):
        await _server(db_session, name=f"Server {index}")

    assert (await admin_client.get("/api/exports/servers")).status_code == 200
    # The same authenticated session is still good for an ordinary request.
    assert (await admin_client.get("/api/servers")).status_code == 200
