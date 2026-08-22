"""Password hashing and session token handling.

Passwords use Argon2id, the current password-hashing recommendation. Session
tokens are JWTs carried in an httpOnly cookie, so JavaScript on the page can
never read them — which removes the whole class of token theft that follows a
cross-site scripting bug.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from backend.core.config import Settings, get_settings
from backend.core.errors import AuthenticationError
from backend.core.logging import get_logger

logger = get_logger(__name__)

# Defaults follow the argon2-cffi recommendation. Raising these raises login
# cost for legitimate users as much as for an attacker, so they are tuned
# rather than maximised.
_hasher = PasswordHasher()


class TokenType(StrEnum):
    """Distinguishes token purposes.

    A refresh token must not be usable as an access token; carrying the purpose
    in the payload and checking it on every decode is what enforces that.
    """

    ACCESS = "access"
    REFRESH = "refresh"


def hash_password(password: str) -> str:
    """Hash a password for storage."""
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Check a password against a stored hash.

    Returns False rather than raising for every failure mode — a malformed
    stored hash is an authentication failure, not a server error.
    """
    try:
        _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    return True


def password_needs_rehash(password_hash: str) -> bool:
    """True when a stored hash uses outdated parameters.

    Lets the cost factor be raised over time: the hash is upgraded on the next
    successful login rather than requiring a password reset.
    """
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def create_token(
    subject: str | int,
    *,
    token_type: TokenType = TokenType.ACCESS,
    role: str | None = None,
    settings: Settings | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """Mint a signed token.

    Includes a unique ``jti`` so an individual token can be revoked once a
    denylist exists, and ``iat``/``nbf`` so a token cannot be presented before
    it was issued.
    """
    settings = settings or get_settings()
    now = datetime.now(UTC)

    if expires_delta is None:
        expires_delta = (
            timedelta(minutes=settings.jwt_access_token_ttl_minutes)
            if token_type is TokenType.ACCESS
            else timedelta(days=settings.jwt_refresh_token_ttl_days)
        )

    payload: dict[str, Any] = {
        "sub": str(subject),
        "type": token_type.value,
        "iat": now,
        "nbf": now,
        "exp": now + expires_delta,
        "jti": secrets.token_urlsafe(16),
    }
    if role is not None:
        payload["role"] = role

    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_token(
    token: str,
    *,
    expected_type: TokenType = TokenType.ACCESS,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Verify and decode a token.

    Raises AuthenticationError for every rejection, so a caller cannot
    accidentally treat an expired token as valid. The algorithm is pinned to
    the configured one: accepting whatever the token header claims is how
    "alg: none" and HMAC-vs-RSA confusion attacks work.
    """
    settings = settings or get_settings()

    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "iat", "sub", "type"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Your session has expired. Sign in again.") from exc
    except jwt.InvalidTokenError as exc:
        # Deliberately uniform: distinguishing "bad signature" from "malformed"
        # tells an attacker which half of a forgery attempt worked.
        logger.info("Rejected token", extra={"reason": type(exc).__name__})
        raise AuthenticationError("Invalid authentication credentials.") from exc

    if payload.get("type") != expected_type.value:
        raise AuthenticationError("Invalid authentication credentials.")

    return payload
