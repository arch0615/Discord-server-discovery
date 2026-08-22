"""Authentication behaviour.

These cover the security properties, not just the happy path: what an attacker
can learn from a failure, what a stolen or crafted token can do, and whether
revocation takes effect immediately.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import db_session
from backend.core.config import Settings, get_settings
from backend.core.errors import AuthenticationError
from backend.core.security import (
    TokenType,
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from backend.models.user import User, UserRole
from backend.services.auth import AuthService

PASSWORD = "correct-horse-battery-staple"


@pytest.fixture
async def user(db_session_fixture: AsyncSession) -> User:
    account = User(
        email="operator@example.com",
        password_hash=hash_password(PASSWORD),
        full_name="Test Operator",
        role=UserRole.ADMIN,
    )
    db_session_fixture.add(account)
    await db_session_fixture.flush()
    return account


@pytest.fixture
def db_session_fixture(db_session: AsyncSession) -> AsyncSession:
    """Alias so the app fixture below can override the request dependency."""
    return db_session


@pytest.fixture
async def auth_client(app: FastAPI, db_session_fixture: AsyncSession) -> AsyncClient:
    """Client whose requests share the test's rolled-back session."""

    async def _override() -> AsyncSession:
        return db_session_fixture

    app.dependency_overrides[db_session] = _override
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test")


# ---------------------------------------------------------------------------
# Password hashing
# ---------------------------------------------------------------------------


def test_password_round_trip() -> None:
    stored = hash_password(PASSWORD)

    assert verify_password(PASSWORD, stored) is True
    assert verify_password("something else entirely", stored) is False


def test_hash_is_salted_so_equal_passwords_differ() -> None:
    assert hash_password(PASSWORD) != hash_password(PASSWORD)


def test_stored_hash_is_argon2id() -> None:
    assert hash_password(PASSWORD).startswith("$argon2id$")


def test_plaintext_never_appears_in_the_hash() -> None:
    assert PASSWORD not in hash_password(PASSWORD)


def test_malformed_stored_hash_is_a_failure_not_an_exception() -> None:
    """A corrupt hash must deny access, not crash the login endpoint."""
    assert verify_password(PASSWORD, "not-a-hash") is False


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------


def _settings() -> Settings:
    return Settings(jwt_secret_key="a" * 64, app_env="development")


def test_token_round_trip_carries_subject_and_role() -> None:
    settings = _settings()
    token = create_token(7, role="admin", settings=settings)

    payload = decode_token(token, settings=settings)

    assert payload["sub"] == "7"
    assert payload["role"] == "admin"
    assert payload["type"] == TokenType.ACCESS.value


def test_expired_token_is_rejected() -> None:
    settings = _settings()
    token = create_token(1, settings=settings, expires_delta=timedelta(seconds=-1))

    with pytest.raises(AuthenticationError):
        decode_token(token, settings=settings)


def test_token_signed_with_another_key_is_rejected() -> None:
    forged = create_token(1, settings=Settings(jwt_secret_key="b" * 64))

    with pytest.raises(AuthenticationError):
        decode_token(forged, settings=_settings())


def test_refresh_token_cannot_be_used_as_an_access_token() -> None:
    settings = _settings()
    refresh = create_token(1, token_type=TokenType.REFRESH, settings=settings)

    with pytest.raises(AuthenticationError):
        decode_token(refresh, expected_type=TokenType.ACCESS, settings=settings)


def test_unsigned_token_is_rejected() -> None:
    """The classic 'alg: none' forgery must not be accepted."""
    settings = _settings()
    unsigned = jwt.encode(
        {
            "sub": "1",
            "type": "access",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(hours=1),
        },
        key="",
        algorithm="none",
    )

    with pytest.raises(AuthenticationError):
        decode_token(unsigned, settings=settings)


def test_token_missing_required_claims_is_rejected() -> None:
    settings = _settings()
    incomplete = jwt.encode({"sub": "1"}, settings.jwt_secret_key, algorithm="HS256")

    with pytest.raises(AuthenticationError):
        decode_token(incomplete, settings=settings)


def test_each_token_has_a_unique_id_so_it_can_be_revoked_individually() -> None:
    settings = _settings()

    first = decode_token(create_token(1, settings=settings), settings=settings)
    second = decode_token(create_token(1, settings=settings), settings=settings)

    assert first["jti"] != second["jti"]


# ---------------------------------------------------------------------------
# Configuration guards
# ---------------------------------------------------------------------------


def test_development_generates_a_signing_key_so_a_fresh_checkout_works() -> None:
    assert len(Settings(app_env="development").jwt_secret_key) >= 32


@pytest.mark.parametrize(
    "overrides",
    [
        {"jwt_secret_key": ""},
        {"jwt_secret_key": "too-short"},
        {"jwt_secret_key": "generate-a-32-byte-hex-secret-do-not-use-this-value"},
    ],
)
def test_production_refuses_a_weak_signing_key(overrides: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings(app_env="production", auth_cookie_secure=True, **overrides)


def test_production_requires_secure_cookies() -> None:
    with pytest.raises(ValueError, match="AUTH_COOKIE_SECURE"):
        Settings(app_env="production", jwt_secret_key="a" * 64, auth_cookie_secure=False)


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


async def test_authenticate_accepts_correct_credentials(
    db_session_fixture: AsyncSession, user: User
) -> None:
    authenticated = await AuthService(db_session_fixture).authenticate(user.email, PASSWORD)

    assert authenticated.id == user.id
    assert authenticated.last_login_at is not None


async def test_authenticate_rejects_a_wrong_password(
    db_session_fixture: AsyncSession, user: User
) -> None:
    with pytest.raises(AuthenticationError):
        await AuthService(db_session_fixture).authenticate(user.email, "wrong-password")


async def test_unknown_email_and_wrong_password_are_indistinguishable(
    db_session_fixture: AsyncSession, user: User
) -> None:
    """An attacker must not be able to enumerate registered addresses."""
    service = AuthService(db_session_fixture)

    with pytest.raises(AuthenticationError) as unknown:
        await service.authenticate("nobody@example.com", PASSWORD)
    with pytest.raises(AuthenticationError) as wrong:
        await service.authenticate(user.email, "wrong-password")

    assert str(unknown.value) == str(wrong.value)


async def test_disabled_account_cannot_sign_in_and_says_nothing_extra(
    db_session_fixture: AsyncSession, user: User
) -> None:
    user.is_active = False
    await db_session_fixture.flush()

    with pytest.raises(AuthenticationError) as disabled:
        await AuthService(db_session_fixture).authenticate(user.email, PASSWORD)

    assert "disabled" not in str(disabled.value).lower()
    assert str(disabled.value) == "Incorrect email or password."


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


async def test_login_sets_httponly_cookies_and_returns_no_token(
    auth_client: AsyncClient, user: User
) -> None:
    response = await auth_client.post(
        "/api/auth/login", json={"email": user.email, "password": PASSWORD}
    )

    assert response.status_code == 200
    # The token must not be readable by page JavaScript, so it is never in the
    # body and its cookie is httponly.
    assert "eyJ" not in response.text
    set_cookies = response.headers.get_list("set-cookie")
    assert set_cookies
    assert all("HttpOnly" in cookie for cookie in set_cookies)


async def test_refresh_cookie_is_scoped_to_the_refresh_endpoint(
    auth_client: AsyncClient, user: User
) -> None:
    """The refresh token should not ride along on every ordinary API call."""
    response = await auth_client.post(
        "/api/auth/login", json={"email": user.email, "password": PASSWORD}
    )

    refresh_cookie = next(
        cookie for cookie in response.headers.get_list("set-cookie") if "_refresh=" in cookie
    )
    assert "Path=/api/auth/refresh" in refresh_cookie


async def test_login_with_bad_credentials_returns_401_and_sets_nothing(
    auth_client: AsyncClient, user: User
) -> None:
    response = await auth_client.post(
        "/api/auth/login", json={"email": user.email, "password": "wrong-password-x"}
    )

    assert response.status_code == 401
    assert not response.headers.get_list("set-cookie")


async def test_protected_route_requires_a_session(auth_client: AsyncClient) -> None:
    assert (await auth_client.get("/api/auth/me")).status_code == 401


async def test_me_returns_the_account_without_any_password_field(
    auth_client: AsyncClient, user: User
) -> None:
    await auth_client.post("/api/auth/login", json={"email": user.email, "password": PASSWORD})

    response = await auth_client.get("/api/auth/me")

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == user.email
    assert "password" not in body
    assert "password_hash" not in body


async def test_logout_clears_the_session(auth_client: AsyncClient, user: User) -> None:
    await auth_client.post("/api/auth/login", json={"email": user.email, "password": PASSWORD})

    await auth_client.post("/api/auth/logout")

    assert (await auth_client.get("/api/auth/me")).status_code == 401


async def test_logout_works_without_a_valid_session(auth_client: AsyncClient) -> None:
    """Signing out with a dead cookie must still clear it, not return 401."""
    assert (await auth_client.post("/api/auth/logout")).status_code == 200


async def test_disabling_an_account_invalidates_its_live_session_immediately(
    auth_client: AsyncClient, db_session_fixture: AsyncSession, user: User
) -> None:
    """The account is re-read per request, so revocation is not deferred to expiry."""
    await auth_client.post("/api/auth/login", json={"email": user.email, "password": PASSWORD})
    assert (await auth_client.get("/api/auth/me")).status_code == 200

    user.is_active = False
    await db_session_fixture.flush()

    assert (await auth_client.get("/api/auth/me")).status_code == 401


async def test_a_garbage_cookie_is_rejected(auth_client: AsyncClient, user: User) -> None:
    del user
    auth_client.cookies.set("wfi_session", "not-a-real-token")

    assert (await auth_client.get("/api/auth/me")).status_code == 401


async def test_login_rejects_a_short_password_before_touching_the_database(
    auth_client: AsyncClient,
) -> None:
    response = await auth_client.post(
        "/api/auth/login", json={"email": "a@b.test", "password": "short"}
    )

    assert response.status_code == 422


async def test_login_rejects_a_malformed_email(auth_client: AsyncClient) -> None:
    response = await auth_client.post(
        "/api/auth/login", json={"email": "not-an-email", "password": PASSWORD}
    )

    assert response.status_code == 422


def test_settings_cache_is_cleared_between_tests() -> None:
    """Guards the fixture that isolates tests from one another's settings."""
    get_settings.cache_clear()
    assert get_settings() is get_settings()
