"""FastAPI application entry point.

Run locally with::

    uv run uvicorn backend.main:app --reload
"""

from __future__ import annotations

import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from backend import __version__
from backend.api.router import api_router
from backend.core.config import Settings, get_settings
from backend.core.context import request_context
from backend.core.database import dispose_engine
from backend.core.errors import register_exception_handlers
from backend.core.logging import configure_logging, get_logger
from backend.core.monitoring import configure_sentry
from backend.core.redis import close_client

logger = get_logger(__name__)

#: A request id reaches the logs, so anything that is not a plain identifier
#: is dropped rather than trusted.
_SAFE_REQUEST_ID = re.compile(r"[^A-Za-z0-9._-]")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Start-up and shut-down.

    The database and Redis pools are created lazily on first use and disposed
    here, so a shut-down never leaves connections open.
    """
    settings: Settings = get_settings()
    configure_logging(settings)
    logger.info(
        "Starting application",
        extra={
            "service": settings.app_name,
            "version": __version__,
            "environment": settings.app_env,
        },
    )

    yield

    logger.info("Shutting down application")
    await dispose_engine()
    await close_client()


def create_app() -> FastAPI:
    """Build the application.

    A factory rather than a module-level instance so tests can construct an app
    against a different environment without re-importing the module.
    """
    settings = get_settings()
    configure_logging(settings)
    # Before the app is built, so an exception raised during construction is
    # itself reported rather than only printed.
    configure_sentry(settings, component="api")

    app = FastAPI(
        title="Discord Workforce Discovery API",
        description=(
            "Discovery, validation, and classification of publicly advertised "
            "Discord communities related to frontline occupations."
        ),
        version=__version__,
        lifespan=lifespan,
        docs_url=settings.docs_url,
        redoc_url=None,
        openapi_url=settings.openapi_url,
    )

    # Credentials are allowed because authentication uses an httpOnly cookie.
    # The origin list is explicit — never "*", which browsers reject alongside
    # credentials anyway.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Accept", "Content-Type", "Authorization", "X-Requested-With"],
        # A cross-origin response hands JavaScript only the safelisted headers
        # unless they are named here. Both of these are read by the export
        # download — the filename the server chose and the row count it wrote —
        # and without them the browser saves a generic name and the UI cannot
        # confirm how much it got. Behind the reverse proxy the two are
        # same-origin and this is moot; a header a client reads should not
        # depend on the deployment topology to arrive.
        expose_headers=["Content-Disposition", "X-Export-Rows", "X-Request-ID"],
        max_age=600,
    )

    @app.middleware("http")
    async def log_requests(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Log one structured line per request, under a correlation id.

        An inbound X-Request-ID is adopted rather than replaced, so a trace
        started by a proxy or a client survives into this service's logs. The
        id is echoed back on the response, which is what lets someone reporting
        a problem hand over the one string that finds every line about it.
        """
        inbound = request.headers.get("X-Request-ID")
        # A client-supplied value ends up in log files, so it is bounded and
        # stripped of anything that could forge a second field in a line.
        safe = _SAFE_REQUEST_ID.sub("", inbound or "")[:64] or None

        with request_context(safe) as request_id:
            started = time.perf_counter()
            try:
                response = await call_next(request)
            except Exception:
                # The handler logs the traceback; this records that the request
                # ended, so a request with no completion line is unambiguously
                # one that is still running.
                duration_ms = (time.perf_counter() - started) * 1000
                logger.warning(
                    "%s %s failed",
                    request.method,
                    request.url.path,
                    extra={
                        "method": request.method,
                        "path": request.url.path,
                        "duration_ms": round(duration_ms, 2),
                    },
                )
                raise

            duration_ms = (time.perf_counter() - started) * 1000

            logger.info(
                "%s %s %s",
                request.method,
                request.url.path,
                response.status_code,
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round(duration_ms, 2),
                },
            )
            response.headers["X-Response-Time-Ms"] = f"{duration_ms:.2f}"
            response.headers["X-Request-ID"] = request_id
            _apply_security_headers(response, settings)
            return response

    register_exception_handlers(app)
    app.include_router(api_router)

    return app


def _apply_security_headers(response: Response, settings: Settings) -> None:
    """Headers this service sets for itself.

    Nginx sets these too, and in a deployment behind it they are redundant.
    That is the point: the API is reachable directly in the development stack
    and in any deployment fronted by something other than this project's proxy,
    and a header that only exists when a particular proxy is present is one
    that will eventually be missing.

    No Content-Security-Policy here. This service answers JSON, not documents,
    and a policy on an API response protects nothing while giving the false
    impression the pages are covered — the proxy sets the one that matters.
    """
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    # An API response has no business being framed.
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    # Authenticated JSON must never be held by a shared cache.
    response.headers.setdefault("Cache-Control", "no-store")

    if settings.is_production and settings.auth_cookie_secure:
        # Only over HTTPS, and only in production. A browser that has seen this
        # header refuses plain HTTP for the stated period and there is no way
        # to withdraw it early, so sending it from a development server would
        # break that developer's other local sites.
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
        )


app = create_app()
