"""Shared FastAPI dependencies."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings, get_settings
from backend.core.database import get_db_session
from backend.core.errors import AuthenticationError, PermissionError_
from backend.core.security import TokenType, decode_token
from backend.models.user import User, UserRole
from backend.repositories.user import UserRepository


async def db_session() -> AsyncIterator[AsyncSession]:
    """One database session per request."""
    async for session in get_db_session():
        yield session


DbSession = Annotated[AsyncSession, Depends(db_session)]
AppSettings = Annotated[Settings, Depends(get_settings)]


async def current_user(request: Request, session: DbSession, settings: AppSettings) -> User:
    """Resolve the signed-in account from the session cookie.

    The token is read from an httpOnly cookie rather than an Authorization
    header, so the browser attaches it automatically and page JavaScript can
    never read it.

    The account is loaded from the database on every request rather than being
    trusted from the token claims: a token minted before an account was
    disabled must stop working immediately, not when it happens to expire.
    """
    token = request.cookies.get(settings.auth_cookie_name)
    if not token:
        raise AuthenticationError("Authentication is required.")

    payload = decode_token(token, expected_type=TokenType.ACCESS, settings=settings)

    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise AuthenticationError("Invalid authentication credentials.") from exc

    user = await UserRepository(session).get(user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("Invalid authentication credentials.")

    return user


CurrentUser = Annotated[User, Depends(current_user)]


def require_role(*allowed: UserRole) -> Callable[[User], Awaitable[User]]:
    """Build a dependency that admits only the listed roles."""

    async def _guard(user: CurrentUser) -> User:
        if user.role not in allowed:
            raise PermissionError_(
                "Your account does not have permission to perform this action."
            )
        return user

    return _guard


#: Write operations that change discovery configuration or delete data.
RequireAdmin = Annotated[User, Depends(require_role(UserRole.ADMIN))]

#: Everything an operator does day to day.
RequireResearcher = Annotated[User, Depends(require_role(UserRole.ADMIN, UserRole.RESEARCHER))]
