"""Application error types and the handlers that render them.

Two rules drive this module:

* Every error response has the same JSON shape, so the frontend can rely on it
  (``{"detail": ..., "code": ...}``).
* Internal detail never leaks. Stack traces and database messages are logged,
  never returned (use case UC-99).
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.core.logging import get_logger

logger = get_logger(__name__)


class AppError(Exception):
    """Base class for errors this application raises deliberately."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    code: str = "internal_error"
    message: str = "An unexpected error occurred."

    def __init__(self, message: str | None = None, *, code: str | None = None) -> None:
        self.message = message or self.message
        self.code = code or self.code
        super().__init__(self.message)


class NotFoundError(AppError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"
    message = "The requested resource does not exist."


class ConflictError(AppError):
    status_code = status.HTTP_409_CONFLICT
    code = "conflict"
    message = "The request conflicts with the current state."


class ValidationError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "validation_error"
    message = "The request was not valid."


class AuthenticationError(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "unauthenticated"
    message = "Authentication is required."


class PermissionError_(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "forbidden"
    message = "You do not have permission to perform this action."


class RateLimitError(AppError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "rate_limited"
    message = "Too many requests. Try again shortly."


class TooManyAttemptsError(AppError):
    """Too many recent sign-in attempts.

    Says nothing about which limit was reached or whether the account exists;
    either would tell an attacker something they did not have.
    """

    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "too_many_attempts"
    message = "Too many recent attempts. Try again shortly."

    def __init__(self, retry_after: int = 0) -> None:
        self.retry_after = retry_after
        super().__init__(self.message)


class ExternalServiceError(AppError):
    """An upstream source, search provider, or AI provider failed."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "upstream_error"
    message = "An upstream service is unavailable."


def _error_response(
    status_code: int, detail: str, code: str, extra: dict[str, Any] | None = None
) -> JSONResponse:
    body: dict[str, Any] = {"detail": detail, "code": code}
    if extra:
        body.update(extra)
    return JSONResponse(status_code=status_code, content=body)


def register_exception_handlers(app: FastAPI) -> None:
    """Attach the handlers that give every failure a consistent shape."""

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        # Deliberate errors are expected control flow; log at info unless 5xx.
        log = logger.exception if exc.status_code >= 500 else logger.info
        log("Application error", extra={"code": exc.code, "status": exc.status_code})

        response = _error_response(exc.status_code, exc.message, exc.code)
        # A 429 that does not say when to come back invites a tight retry loop.
        retry_after = getattr(exc, "retry_after", 0)
        if retry_after:
            response.headers["Retry-After"] = str(int(retry_after))
        return response

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return _error_response(
            exc.status_code,
            str(exc.detail),
            f"http_{exc.status_code}",
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return _error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "The request was not valid.",
            "validation_error",
            {"errors": jsonable_encoder(exc.errors())},
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(_request: Request, exc: Exception) -> JSONResponse:
        # The traceback goes to the log; the client gets a generic message so
        # internals are never exposed (use case UC-99).
        logger.exception("Unhandled exception", extra={"error_type": type(exc).__name__})
        return _error_response(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "An unexpected error occurred.",
            "internal_error",
        )
