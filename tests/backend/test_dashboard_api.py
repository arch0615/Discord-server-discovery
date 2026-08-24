"""Dashboard aggregates (use cases UC-02 to UC-07)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import InviteStatus, JobStatus, SourceType
from backend.models.discovery import DiscoveryJob
from backend.models.occupation import Occupation
from backend.models.server import ServerOccupation
from backend.services.dashboard import TOP_N
from tests.backend.test_servers_api import _server


async def test_the_dashboard_requires_a_session(api_client: AsyncClient) -> None:
    assert (await api_client.get("/api/dashboard/stats")).status_code == 401


# ---------------------------------------------------------------------------
# Headline counters (use case UC-02)
# ---------------------------------------------------------------------------


async def test_the_counters_reflect_what_is_stored(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session, name="Strong", relevance=92, country="United States")
    await _server(db_session, name="Weak", relevance=41, country="Mexico")
    await _server(
        db_session,
        name="Expired",
        relevance=80,
        invites=(("expiredcode", InviteStatus.EXPIRED),),
    )

    body = (await admin_client.get("/api/dashboard/stats")).json()

    assert body["total_servers"] == 3
    assert body["valid_invites"] == 2
    assert body["expired_invites"] == 1
    # 92 and 80 clear the 75 threshold; 41 does not.
    assert body["high_relevance_servers"] == 2
    assert body["countries"] == 2


async def test_a_merged_community_is_not_counted_twice(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """Its row is kept so the merge can be undone, but it is not a community."""
    canonical = await _server(db_session, name="Canonical")
    duplicate = await _server(db_session, name="Duplicate")
    duplicate.merged_into_id = canonical.id
    await db_session.flush()

    body = (await admin_client.get("/api/dashboard/stats")).json()

    assert body["total_servers"] == 1


async def test_invites_are_counted_per_community_not_per_invite(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """A community with three expired invites is still one community."""
    await _server(
        db_session,
        name="Many invites",
        invites=(
            ("expired1", InviteStatus.EXPIRED),
            ("expired2", InviteStatus.EXPIRED),
            ("expired3", InviteStatus.EXPIRED),
        ),
    )

    body = (await admin_client.get("/api/dashboard/stats")).json()

    assert body["expired_invites"] == 1


async def test_running_and_failed_jobs_are_reported(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all(
        [
            DiscoveryJob(status=JobStatus.RUNNING),
            DiscoveryJob(status=JobStatus.RUNNING),
            DiscoveryJob(status=JobStatus.FAILED),
            DiscoveryJob(status=JobStatus.COMPLETED),
        ]
    )
    await db_session.flush()

    body = (await admin_client.get("/api/dashboard/stats")).json()

    assert body["running_jobs"] == 2
    assert body["failed_jobs"] == 1


async def test_an_empty_installation_reports_zeroes_not_an_error(
    admin_client: AsyncClient,
) -> None:
    """A fresh deployment must show a working dashboard, not a failure."""
    body = (await admin_client.get("/api/dashboard/stats")).json()

    assert body["total_servers"] == 0
    assert body["countries"] == 0


# ---------------------------------------------------------------------------
# Activity (use case UC-03)
# ---------------------------------------------------------------------------


async def test_activity_returns_a_point_for_every_day(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """A gap reads as missing data; a zero reads as a quiet day."""
    await _server(db_session, name="Today")

    body = (await admin_client.get("/api/dashboard/activity", params={"days": 7})).json()

    assert len(body) == 7
    assert body[-1]["value"] == 1
    assert all(point["value"] == 0 for point in body[:-1])


async def test_activity_dates_are_in_order(admin_client: AsyncClient) -> None:
    body = (await admin_client.get("/api/dashboard/activity", params={"days": 5})).json()

    dates = [point["date"] for point in body]
    assert dates == sorted(dates)


async def test_a_community_found_earlier_lands_on_its_own_day(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    server = await _server(db_session, name="Older")
    server.first_discovered_at = datetime.now(UTC) - timedelta(days=3)
    await db_session.flush()

    body = (await admin_client.get("/api/dashboard/activity", params={"days": 7})).json()

    assert body[-4]["value"] == 1
    assert body[-1]["value"] == 0


async def test_the_activity_window_is_bounded(admin_client: AsyncClient) -> None:
    """A year of daily points is already more than a chart can render."""
    assert (
        await admin_client.get("/api/dashboard/activity", params={"days": 5000})
    ).status_code == 422


# ---------------------------------------------------------------------------
# Breakdowns (use cases UC-04 to UC-06)
# ---------------------------------------------------------------------------


async def test_communities_are_grouped_by_occupation(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    occupation = Occupation(name="Warehouse Worker", category="Logistics")
    db_session.add(occupation)
    await db_session.flush()

    for index in range(2):
        server = await _server(db_session, name=f"Warehouse {index}")
        db_session.add(ServerOccupation(server_id=server.id, occupation_id=occupation.id))
    await db_session.flush()

    body = (await admin_client.get("/api/dashboard/by-occupation")).json()

    assert body == [{"label": "Warehouse Worker", "value": 2}]


async def test_a_community_in_two_occupations_counts_under_both(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """It is genuinely relevant to both; splitting it would understate one."""
    server = await _server(db_session, name="Both")
    for name in ("Warehouse Worker", "Delivery Driver"):
        occupation = Occupation(name=name, category="Logistics")
        db_session.add(occupation)
        await db_session.flush()
        db_session.add(ServerOccupation(server_id=server.id, occupation_id=occupation.id))
    await db_session.flush()

    body = (await admin_client.get("/api/dashboard/by-occupation")).json()

    assert {entry["label"] for entry in body} == {"Warehouse Worker", "Delivery Driver"}
    assert all(entry["value"] == 1 for entry in body)


async def test_communities_are_grouped_by_source(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session, name="From Reddit", sources=(SourceType.REDDIT,))
    await _server(db_session, name="From search", sources=(SourceType.SEARCH_ENGINE,))

    body = (await admin_client.get("/api/dashboard/by-source")).json()

    assert {entry["label"] for entry in body} == {"Reddit", "Search Engine"}


async def test_communities_are_grouped_by_country(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _server(db_session, name="A", country="United States")
    await _server(db_session, name="B", country="United States")
    await _server(db_session, name="C", country="Mexico")

    body = (await admin_client.get("/api/dashboard/by-country")).json()

    assert body[0] == {"label": "United States", "value": 2}
    assert body[1] == {"label": "Mexico", "value": 1}


async def test_a_community_with_no_country_is_omitted(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """Country is inferred; a large Unknown bucket would dominate the chart."""
    await _server(db_session, name="Known", country="United States")
    await _server(db_session, name="Unknown", country=None)

    body = (await admin_client.get("/api/dashboard/by-country")).json()

    assert body == [{"label": "United States", "value": 1}]


async def test_a_long_tail_is_folded_into_other_without_losing_rows(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """A breakdown that silently drops rows is worse than no breakdown."""
    for index in range(TOP_N + 4):
        await _server(db_session, name=f"S{index}", country=f"Country {index:02d}")

    body = (await admin_client.get("/api/dashboard/by-country")).json()

    assert len(body) == TOP_N + 1
    assert body[-1]["label"] == "Other"
    assert sum(entry["value"] for entry in body) == TOP_N + 4


# ---------------------------------------------------------------------------
# Relevance distribution (use case UC-07)
# ---------------------------------------------------------------------------


async def test_every_band_is_returned_including_empty_ones(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """An absent column would read as a rendering fault, not as a finding."""
    await _server(db_session, name="Excellent", relevance=95)

    body = (await admin_client.get("/api/dashboard/relevance-distribution")).json()

    assert [entry["label"] for entry in body] == [
        "Excellent",
        "Strong",
        "Possible",
        "Weak",
        "Irrelevant",
    ]
    assert body[0]["value"] == 1
    assert all(entry["value"] == 0 for entry in body[1:])


async def test_scores_land_in_the_band_the_rest_of_the_app_uses(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """The boundaries must match docs/CONVENTIONS.md section 7 exactly."""
    for name, score in (
        ("excellent", 90.0),
        ("strong", 75.0),
        ("possible", 60.0),
        ("weak", 40.0),
        ("irrelevant", 39.9),
    ):
        await _server(db_session, name=name, relevance=score)

    body = (await admin_client.get("/api/dashboard/relevance-distribution")).json()

    assert all(entry["value"] == 1 for entry in body), body


async def test_a_perfect_score_is_excellent_not_uncounted(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """The top band's upper bound has to be exclusive of nothing."""
    await _server(db_session, name="Perfect", relevance=100)

    body = (await admin_client.get("/api/dashboard/relevance-distribution")).json()

    assert body[0]["value"] == 1
    assert sum(entry["value"] for entry in body) == 1
