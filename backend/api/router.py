"""Root API router.

Every resource router is mounted here under the ``/api`` prefix, so the reverse
proxy can route ``/api/`` to this service and ``/`` to the frontend — which is
what keeps the two same-site and lets authentication use an httpOnly cookie
(docs/CONVENTIONS.md section 10).
"""

from __future__ import annotations

from fastapi import APIRouter

from backend.api.routes import (
    auth,
    dashboard,
    discovery,
    exports,
    health,
    keywords,
    occupations,
    queries,
    servers,
    sources,
)

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(dashboard.router)
api_router.include_router(occupations.router)
api_router.include_router(keywords.router)
api_router.include_router(queries.router)
api_router.include_router(servers.router)
api_router.include_router(discovery.router)
api_router.include_router(exports.router)
api_router.include_router(sources.router)
