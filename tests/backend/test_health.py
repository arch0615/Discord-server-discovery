"""Health and readiness endpoints."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from backend.core.database import DatabaseHealth
from backend.core.redis import RedisHealth


@pytest.fixture
def reachable_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pretend the database answers, without needing a live server."""

    async def _healthy() -> DatabaseHealth:
        return DatabaseHealth(reachable=True, latency_ms=1.23)

    monkeypatch.setattr("backend.api.routes.health.check_database_health", _healthy)


@pytest.fixture(autouse=True)
def reachable_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    """Redis answers unless a test says otherwise.

    Autouse because readiness now reports it, and every test that is not
    specifically about Redis should not depend on one being installed.
    """

    async def _healthy(client: object | None = None) -> RedisHealth:
        return RedisHealth(reachable=True, latency_ms=0.5)

    monkeypatch.setattr("backend.api.routes.health.check_redis_health", _healthy)


@pytest.fixture
def unreachable_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _down(client: object | None = None) -> RedisHealth:
        return RedisHealth(reachable=False, error="ConnectionError")

    monkeypatch.setattr("backend.api.routes.health.check_redis_health", _down)


@pytest.fixture
def unreachable_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pretend the database is down."""

    async def _down() -> DatabaseHealth:
        return DatabaseHealth(reachable=False, error="ConnectionRefusedError")

    monkeypatch.setattr("backend.api.routes.health.check_database_health", _down)


async def test_health_reports_process_is_up(client: AsyncClient) -> None:
    response = await client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["service"]
    assert body["version"]
    assert body["environment"] in {"development", "staging", "production"}


async def test_liveness_answers_even_when_the_database_is_down(
    client: AsyncClient, unreachable_database: None
) -> None:
    """Liveness must not depend on any external component."""
    response = await client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


async def test_readiness_is_healthy_when_components_answer(
    client: AsyncClient, reachable_database: None
) -> None:
    response = await client.get("/api/health/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert {c["name"] for c in body["components"]} == {"postgresql", "redis"}
    assert all(c["status"] == "healthy" for c in body["components"])


async def test_readiness_reports_503_when_a_component_is_unavailable(
    client: AsyncClient, unreachable_database: None
) -> None:
    response = await client.get("/api/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unavailable"
    component = next(c for c in body["components"] if c["name"] == "postgresql")
    assert component["status"] == "unavailable"


async def test_readiness_does_not_leak_connection_details(
    client: AsyncClient, unreachable_database: None
) -> None:
    response = await client.get("/api/health/ready")

    assert "postgresql://" not in response.text
    assert "password" not in response.text.lower()


async def test_response_time_header_is_present(client: AsyncClient) -> None:
    response = await client.get("/api/health")

    assert "X-Response-Time-Ms" in response.headers
    assert float(response.headers["X-Response-Time-Ms"]) >= 0


async def test_readiness_reports_503_when_redis_is_unavailable(
    client: AsyncClient, reachable_database: None, unreachable_redis: None
) -> None:
    """Every dependency is reported, not only the database."""
    response = await client.get("/api/health/ready")

    assert response.status_code == 503
    component = next(c for c in response.json()["components"] if c["name"] == "redis")
    assert component["status"] == "unavailable"
