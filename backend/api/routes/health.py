"""Liveness and readiness endpoints.

``/health`` answers "is the process up" and must stay dependency-free so it
still responds when a downstream component is broken. ``/health/ready`` reports
each dependency's state and is the endpoint a load balancer or monitor should
poll (use case UC-82).
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field

from backend import __version__
from backend.core.config import Settings, get_settings
from backend.core.database import check_database_health
from backend.core.redis import check_redis_health

router = APIRouter(tags=["health"])

ComponentStatus = Literal["healthy", "degraded", "unavailable", "not_configured"]


class ComponentHealth(BaseModel):
    """State of one dependency."""

    name: str
    status: ComponentStatus
    detail: str | None = None


class HealthResponse(BaseModel):
    """Process liveness."""

    status: Literal["healthy"] = "healthy"
    service: str
    version: str
    environment: str


class ReadinessResponse(BaseModel):
    """Aggregate readiness across dependencies."""

    status: Literal["healthy", "degraded", "unavailable"]
    service: str
    version: str
    components: list[ComponentHealth] = Field(default_factory=list)


@router.get("/health", response_model=HealthResponse, summary="Liveness probe")
async def health() -> HealthResponse:
    """Report that the process is running.

    Intentionally touches nothing external, so it stays truthful about the
    process even while a dependency is down.
    """
    settings: Settings = get_settings()
    return HealthResponse(
        service=settings.app_name,
        version=__version__,
        environment=settings.app_env,
    )


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe",
    responses={503: {"description": "One or more dependencies are unavailable"}},
)
async def readiness(response: Response) -> ReadinessResponse:
    """Report the state of each dependency.

    Further components register here as the phases that introduce them land.
    """
    settings: Settings = get_settings()
    components: list[ComponentHealth] = []

    database = await check_database_health()
    components.append(
        ComponentHealth(
            name="postgresql",
            status="healthy" if database.reachable else "unavailable",
            detail=(
                f"{database.latency_ms} ms"
                if database.reachable
                else f"unreachable ({database.error})"
            ),
        )
    )

    cache = await check_redis_health()
    components.append(
        ComponentHealth(
            name="redis",
            status="healthy" if cache.reachable else "unavailable",
            detail=(
                f"{cache.latency_ms} ms" if cache.reachable else f"unreachable ({cache.error})"
            ),
        )
    )

    if any(component.status == "unavailable" for component in components):
        overall: Literal["healthy", "degraded", "unavailable"] = "unavailable"
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    elif any(component.status == "degraded" for component in components):
        overall = "degraded"
    else:
        overall = "healthy"

    return ReadinessResponse(
        status=overall,
        service=settings.app_name,
        version=__version__,
        components=components,
    )
