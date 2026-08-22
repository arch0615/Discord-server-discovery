"""Health and readiness endpoints."""

from __future__ import annotations

from httpx import AsyncClient


async def test_health_reports_process_is_up(client: AsyncClient) -> None:
    response = await client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["service"]
    assert body["version"]
    assert body["environment"] in {"development", "staging", "production"}


async def test_readiness_reports_component_states(client: AsyncClient) -> None:
    response = await client.get("/api/health/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert isinstance(body["components"], list)


async def test_response_time_header_is_present(client: AsyncClient) -> None:
    response = await client.get("/api/health")

    assert "X-Response-Time-Ms" in response.headers
    assert float(response.headers["X-Response-Time-Ms"]) >= 0
