"""Error handling contract.

Every failure must use the same JSON shape and must never leak internals.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from backend.core.errors import ConflictError, NotFoundError


async def test_unknown_route_returns_standard_error_shape(client: AsyncClient) -> None:
    response = await client.get("/api/does-not-exist")

    assert response.status_code == 404
    body = response.json()
    assert set(body) >= {"detail", "code"}
    assert body["code"] == "http_404"


@pytest.mark.parametrize(
    ("error", "expected_status", "expected_code"),
    [
        (NotFoundError, 404, "not_found"),
        (ConflictError, 409, "conflict"),
    ],
)
async def test_application_errors_map_to_their_status(
    app: FastAPI,
    error: type[Exception],
    expected_status: int,
    expected_code: str,
) -> None:
    @app.get("/api/_raise")
    async def _raise() -> None:
        raise error()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/_raise")

    assert response.status_code == expected_status
    assert response.json()["code"] == expected_code


async def test_unexpected_error_does_not_leak_internals(app: FastAPI) -> None:
    # A fake credential the handler must never echo back to the client.
    sensitive_detail = "connection string postgres://user:hunter2@db/prod"

    @app.get("/api/_boom")
    async def _boom() -> None:
        raise RuntimeError(sensitive_detail)

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/_boom")

    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "internal_error"
    assert sensitive_detail not in response.text
    assert "RuntimeError" not in response.text
    assert "Traceback" not in response.text
