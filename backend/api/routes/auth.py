"""Authentication endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response, status

from backend.api.deps import AppSettings, CurrentUser, DbSession
from backend.core.config import Settings
from backend.core.errors import AuthenticationError
from backend.core.security import TokenType, create_token, decode_token
from backend.repositories.user import UserRepository
from backend.schemas.auth import LoginRequest, LoginResponse, UserRead
from backend.schemas.common import MessageResponse
from backend.services.auth import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])

# Refresh tokens are only ever sent to the refresh endpoint, so the cookie is
# scoped to that path and is not attached to every ordinary API call.
REFRESH_COOKIE_PATH = "/api/auth/refresh"


def _set_session_cookies(
    response: Response, access_token: str, refresh_token: str, settings: Settings
) -> None:
    """Attach the session cookies.

    httponly stops page JavaScript reading them, samesite blunts cross-site
    request forgery, and secure keeps them off plaintext connections. The
    max_age values mirror the token lifetimes so a stale cookie is not left
    behind after its token has expired.
    """
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=access_token,
        max_age=settings.jwt_access_token_ttl_minutes * 60,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite=settings.auth_cookie_samesite,
        path="/",
    )
    response.set_cookie(
        key=f"{settings.auth_cookie_name}_refresh",
        value=refresh_token,
        max_age=settings.jwt_refresh_token_ttl_days * 24 * 60 * 60,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite=settings.auth_cookie_samesite,
        path=REFRESH_COOKIE_PATH,
    )


def _clear_session_cookies(response: Response, settings: Settings) -> None:
    """Remove the session cookies.

    The delete must repeat the flags the cookie was set with, or the browser
    treats it as a different cookie and the original survives.
    """
    response.delete_cookie(
        key=settings.auth_cookie_name,
        path="/",
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite=settings.auth_cookie_samesite,
    )
    response.delete_cookie(
        key=f"{settings.auth_cookie_name}_refresh",
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite=settings.auth_cookie_samesite,
    )


@router.post(
    "/login",
    response_model=LoginResponse,
    summary="Sign in",
    responses={401: {"description": "Incorrect email or password"}},
)
async def login(
    payload: LoginRequest,
    response: Response,
    session: DbSession,
    settings: AppSettings,
) -> LoginResponse:
    """Exchange credentials for a session (use case UC-01).

    The tokens are returned as httpOnly cookies rather than in the response
    body, so they are never available to page JavaScript.
    """
    service = AuthService(session)
    user = await service.authenticate(payload.email, payload.password)
    access_token, refresh_token = service.issue_tokens(user)

    # The service updates last_login_at and may upgrade the password hash.
    await session.commit()

    _set_session_cookies(response, access_token, refresh_token, settings)
    return LoginResponse(user=UserRead.model_validate(user))


@router.post("/logout", response_model=MessageResponse, summary="Sign out")
async def logout(response: Response, settings: AppSettings) -> MessageResponse:
    """Clear the session.

    Deliberately requires no authentication: signing out with an already
    expired or malformed cookie must still clear it rather than returning 401
    and leaving the browser holding a dead session.
    """
    _clear_session_cookies(response, settings)
    return MessageResponse(message="Signed out.")


@router.get("/me", response_model=UserRead, summary="Current account")
async def me(user: CurrentUser) -> UserRead:
    """Return the signed-in account.

    The frontend calls this on load to decide whether to show the application
    or redirect to the sign-in page (use case UC-97).
    """
    return UserRead.model_validate(user)


@router.post(
    "/refresh",
    response_model=LoginResponse,
    summary="Refresh the session",
    responses={401: {"description": "Refresh token missing, expired, or invalid"}},
)
async def refresh(
    request: Request,
    response: Response,
    session: DbSession,
    settings: AppSettings,
) -> LoginResponse:
    """Issue a fresh session from a valid refresh token.

    The account is re-read from the database rather than trusted from the token
    claims, so a refresh cannot resurrect a session for an account that was
    disabled or deleted since the refresh token was minted.
    """
    token = request.cookies.get(f"{settings.auth_cookie_name}_refresh")
    if not token:
        raise AuthenticationError("Your session has expired. Sign in again.")

    payload = decode_token(token, expected_type=TokenType.REFRESH, settings=settings)

    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise AuthenticationError("Invalid authentication credentials.") from exc

    user = await UserRepository(session).get(user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("Invalid authentication credentials.")

    access_token = create_token(
        user.id, token_type=TokenType.ACCESS, role=user.role.value, settings=settings
    )
    # The refresh token is reissued too, so an active session rolls forward
    # instead of expiring abruptly at the refresh token's own deadline.
    new_refresh = create_token(user.id, token_type=TokenType.REFRESH, settings=settings)

    _set_session_cookies(response, access_token, new_refresh, settings)
    return LoginResponse(user=UserRead.model_validate(user))


@router.get(
    "/session",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Session probe",
    responses={204: {"description": "Session is valid"}, 401: {"description": "No session"}},
)
async def session_probe(user: CurrentUser) -> None:
    """Cheap check that a session is still valid, with no body."""
    del user
