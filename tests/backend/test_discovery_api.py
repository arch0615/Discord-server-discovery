"""Discovery job endpoints (use cases UC-09, UC-40, UC-43, UC-74)."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from kombu.exceptions import OperationalError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.enums import JobStatus, KeywordType
from backend.models.discovery import DiscoveryJob
from backend.models.occupation import Keyword, Occupation


async def _occupation(session: AsyncSession, *, active: bool = True) -> Occupation:
    occupation = Occupation(name="Warehouse Worker", category="Logistics", active=active)
    session.add(occupation)
    await session.flush()
    session.add(
        Keyword(
            occupation_id=occupation.id,
            keyword="warehouse workers",
            keyword_type=KeywordType.PRIMARY,
            priority=9,
        )
    )
    await session.flush()
    return occupation


async def test_starting_a_job_requires_a_session(api_client: AsyncClient) -> None:
    response = await api_client.post(
        "/api/discovery/start", json={"occupation_id": 1, "sources": ["search_engine"]}
    )

    assert response.status_code == 401


async def test_starting_a_job_returns_immediately_with_its_plan(
    admin_client: AsyncClient, db_session: AsyncSession, no_enqueue: None
) -> None:
    """Queries are generated synchronously so the operator sees the plan."""
    occupation = await _occupation(db_session)

    response = await admin_client.post(
        "/api/discovery/start",
        json={
            "occupation_id": occupation.id,
            "country": "United States",
            "sources": ["search_engine"],
            "max_queries": 5,
            "min_relevance": 60,
        },
    )

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "running"
    assert body["queries_total"] == 5
    assert body["occupation_name"] == "Warehouse Worker"


async def test_a_job_with_nothing_due_completes_with_an_explanation(
    admin_client: AsyncClient, db_session: AsyncSession, no_enqueue: None
) -> None:
    occupation = await _occupation(db_session)
    payload = {
        "occupation_id": occupation.id,
        "sources": ["search_engine"],
        "max_queries": 3,
    }
    await admin_client.post("/api/discovery/start", json=payload)

    from datetime import UTC, datetime

    from sqlalchemy import select

    from backend.models.discovery import SearchQuery

    for query in (await db_session.execute(select(SearchQuery))).scalars().all():
        query.last_run_at = datetime.now(UTC)
    await db_session.flush()

    body = (await admin_client.post("/api/discovery/start", json=payload)).json()

    assert body["status"] == "completed"
    assert body["queries_total"] == 0


async def test_an_inactive_occupation_is_rejected_with_a_conflict(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    occupation = await _occupation(db_session, active=False)

    response = await admin_client.post(
        "/api/discovery/start",
        json={"occupation_id": occupation.id, "sources": ["search_engine"]},
    )

    assert response.status_code == 409


async def test_a_job_requires_at_least_one_source(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    occupation = await _occupation(db_session)

    response = await admin_client.post(
        "/api/discovery/start", json={"occupation_id": occupation.id, "sources": []}
    )

    assert response.status_code == 422


async def test_the_query_budget_is_capped(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """One launch must not be able to spend a day's search quota."""
    occupation = await _occupation(db_session)

    response = await admin_client.post(
        "/api/discovery/start",
        json={
            "occupation_id": occupation.id,
            "sources": ["search_engine"],
            "max_queries": 5000,
        },
    )

    assert response.status_code == 422


async def test_job_progress_is_reported(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    job = DiscoveryJob(
        status=JobStatus.RUNNING,
        queries_total=100,
        queries_processed=68,
        search_results=1483,
        pages_crawled=728,
        invites_found=165,
        unique_servers=97,
        relevant_servers=63,
        duplicates_skipped=48,
        errors=4,
    )
    db_session.add(job)
    await db_session.flush()

    body = (await admin_client.get(f"/api/discovery/jobs/{job.id}")).json()

    assert body["queries_processed"] == 68
    assert body["invites_found"] == 165
    assert body["progress"] == 0.68
    assert body["is_terminal"] is False


async def test_a_finished_job_reports_itself_terminal(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    """So the interface stops polling."""
    job = DiscoveryJob(status=JobStatus.COMPLETED, queries_total=10, queries_processed=10)
    db_session.add(job)
    await db_session.flush()

    body = (await admin_client.get(f"/api/discovery/jobs/{job.id}")).json()

    assert body["is_terminal"] is True
    assert body["progress"] == 1.0


async def test_history_is_newest_first(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    for _ in range(3):
        db_session.add(DiscoveryJob(status=JobStatus.COMPLETED))
        await db_session.flush()

    body = (await admin_client.get("/api/discovery/jobs")).json()

    assert body["total"] == 3
    ids = [row["id"] for row in body["items"]]
    assert ids == sorted(ids, reverse=True)


async def test_history_can_be_filtered_by_state(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all(
        [
            DiscoveryJob(status=JobStatus.COMPLETED),
            DiscoveryJob(status=JobStatus.FAILED),
        ]
    )
    await db_session.flush()

    body = (await admin_client.get("/api/discovery/jobs", params={"status": "failed"})).json()

    assert body["total"] == 1
    assert body["items"][0]["status"] == "failed"


async def test_stopping_a_job_keeps_its_findings(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    job = DiscoveryJob(status=JobStatus.RUNNING, unique_servers=42)
    db_session.add(job)
    await db_session.flush()

    body = (await admin_client.post(f"/api/discovery/jobs/{job.id}/stop")).json()

    assert body["status"] == "stopped"
    assert body["unique_servers"] == 42


async def test_stopping_a_finished_job_is_harmless(
    admin_client: AsyncClient, db_session: AsyncSession
) -> None:
    job = DiscoveryJob(status=JobStatus.COMPLETED)
    db_session.add(job)
    await db_session.flush()

    body = (await admin_client.post(f"/api/discovery/jobs/{job.id}/stop")).json()

    assert body["status"] == "completed"


async def test_an_unknown_job_is_404(admin_client: AsyncClient) -> None:
    assert (await admin_client.get("/api/discovery/jobs/999999")).status_code == 404


async def test_an_unreachable_queue_fails_the_job_instead_of_stranding_it(
    admin_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job is only 'running' once its work is actually on the queue.

    Marking it running first and then failing to publish would leave a job that
    reports progress forever with nothing working on it.
    """
    from workers.discovery import search

    occupation = await _occupation(db_session)

    def refuse(*args: object, **kwargs: object) -> None:
        raise OperationalError("Cannot connect to redis://localhost:6379//")

    monkeypatch.setattr(search.run_query, "delay", refuse)

    response = await admin_client.post(
        "/api/discovery/start",
        json={
            "occupation_id": occupation.id,
            "sources": ["search_engine"],
            "max_queries": 3,
        },
    )

    assert response.status_code == 502
    assert "no work was started" in response.json()["detail"]

    job = (
        await db_session.execute(
            select(DiscoveryJob).order_by(DiscoveryJob.id.desc()).limit(1)
        )
    ).scalar_one()
    await db_session.refresh(job)
    assert job.status is JobStatus.FAILED
    assert "task queue" in (job.last_error or "")


async def test_a_failed_launch_is_not_listed_as_running(
    admin_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The operator's running list stays truthful when a launch fails."""
    from workers.discovery import search

    occupation = await _occupation(db_session)
    monkeypatch.setattr(
        search.run_query,
        "delay",
        lambda *a, **k: (_ for _ in ()).throw(OperationalError("broker down")),
    )

    await admin_client.post(
        "/api/discovery/start",
        json={"occupation_id": occupation.id, "sources": ["search_engine"]},
    )

    running = await admin_client.get("/api/discovery/jobs", params={"status": "running"})
    assert running.json()["total"] == 0

    failed = await admin_client.get("/api/discovery/jobs", params={"status": "failed"})
    assert failed.json()["total"] == 1
