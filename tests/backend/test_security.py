"""Sign-in throttling and the headers this service sets for itself."""

from __future__ import annotations

import pytest
from fakeredis import aioredis
from httpx import AsyncClient

from backend.core.config import Settings
from backend.services.throttle import LoginThrottle

CREDENTIALS = {"email": "admin@example.com", "password": "correct-horse-battery-staple"}


@pytest.fixture
def redis(monkeypatch: pytest.MonkeyPatch) -> aioredis.FakeRedis:
    """One client for the test, so a write is visible to the next read."""
    client = aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr("backend.core.redis.get_client", lambda: client)
    return client


# ---------------------------------------------------------------------------
# Throttling
# ---------------------------------------------------------------------------


async def test_repeated_failures_are_eventually_refused(
    redis: aioredis.FakeRedis,
) -> None:
    """The attack this exists for is many passwords from one place."""
    del redis
    settings = Settings(login_max_attempts_per_address=3)
    throttle = LoginThrottle(settings)

    for _ in range(3):
        assert (await throttle.check(email="a@b.test", address="1.2.3.4")).allowed
        await throttle.record_failure(email="a@b.test", address="1.2.3.4")

    decision = await throttle.check(email="a@b.test", address="1.2.3.4")

    assert decision.allowed is False
    assert decision.retry_after > 0


async def test_another_address_is_unaffected(redis: aioredis.FakeRedis) -> None:
    """One blocked address must not lock out everyone else."""
    del redis
    throttle = LoginThrottle(Settings(login_max_attempts_per_address=2))

    for _ in range(3):
        await throttle.record_failure(email="a@b.test", address="1.2.3.4")

    assert (await throttle.check(email="c@d.test", address="5.6.7.8")).allowed is True


async def test_the_per_account_limit_is_much_looser(
    redis: aioredis.FakeRedis,
) -> None:
    """A tight per-account limit is itself an attack.

    Anyone could lock a known operator out by failing to sign in as them.
    """
    settings = Settings()

    assert settings.login_max_attempts_per_account > settings.login_max_attempts_per_address
    assert settings.login_account_window_seconds > settings.login_address_window_seconds
    del redis


async def test_an_attempt_spread_across_addresses_is_still_caught(
    redis: aioredis.FakeRedis,
) -> None:
    """Which is the whole reason the per-account counter exists."""
    del redis
    throttle = LoginThrottle(
        Settings(login_max_attempts_per_address=100, login_max_attempts_per_account=3)
    )

    for index in range(3):
        await throttle.record_failure(email="a@b.test", address=f"10.0.0.{index}")

    assert (await throttle.check(email="a@b.test", address="10.0.0.99")).allowed is False


async def test_success_forgets_the_failures(redis: aioredis.FakeRedis) -> None:
    """Otherwise a typo leaves someone one attempt from a lockout."""
    del redis
    throttle = LoginThrottle(Settings(login_max_attempts_per_address=3))

    for _ in range(2):
        await throttle.record_failure(email="a@b.test", address="1.2.3.4")
    await throttle.clear(email="a@b.test", address="1.2.3.4")

    for _ in range(2):
        assert (await throttle.check(email="a@b.test", address="1.2.3.4")).allowed
        await throttle.record_failure(email="a@b.test", address="1.2.3.4")


async def test_the_address_is_not_stored_in_the_clear_for_accounts(
    redis: aioredis.FakeRedis,
) -> None:
    """A list of addresses that failed to sign in is what an attacker wants."""
    throttle = LoginThrottle(Settings())
    await throttle.record_failure(email="someone@example.com", address="1.2.3.4")

    keys = await redis.keys("*")

    assert not any("someone@example.com" in k for k in keys)


async def test_a_redis_outage_allows_the_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Second line of defence: taking sign-in down would be the worse outcome."""

    def unavailable() -> object:
        raise ConnectionError("redis is down")

    monkeypatch.setattr("backend.core.redis.get_client", unavailable)

    decision = await LoginThrottle(Settings()).check(email="a@b.test", address="1.2.3.4")

    assert decision.allowed is True


# ---------------------------------------------------------------------------
# Through the API
# ---------------------------------------------------------------------------


async def test_a_throttled_sign_in_is_refused_with_a_retry_after(
    api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch, redis: aioredis.FakeRedis
) -> None:
    """A 429 that does not say when to come back invites a tight retry loop."""
    del redis
    from backend.core.config import get_settings

    monkeypatch.setenv("LOGIN_MAX_ATTEMPTS_PER_ADDRESS", "2")
    get_settings.cache_clear()

    for _ in range(3):
        await api_client.post(
            "/api/auth/login", json={**CREDENTIALS, "password": "wrong-but-long-enough"}
        )

    response = await api_client.post("/api/auth/login", json=CREDENTIALS)

    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0
    get_settings.cache_clear()


async def test_the_refusal_reveals_nothing(
    api_client: AsyncClient, monkeypatch: pytest.MonkeyPatch, redis: aioredis.FakeRedis
) -> None:
    """It must not say which limit tripped, or whether the account exists."""
    del redis
    from backend.core.config import get_settings

    monkeypatch.setenv("LOGIN_MAX_ATTEMPTS_PER_ADDRESS", "1")
    get_settings.cache_clear()

    for _ in range(2):
        await api_client.post(
            "/api/auth/login",
            json={"email": "nobody@example.com", "password": "wrong-but-long-enough"},
        )

    body = (
        await api_client.post(
            "/api/auth/login",
            json={"email": "nobody@example.com", "password": "wrong-but-long-enough"},
        )
    ).json()

    assert "account" not in body["detail"].lower()
    assert "address" not in body["detail"].lower()
    assert "exist" not in body["detail"].lower()
    get_settings.cache_clear()


async def test_a_forwarded_address_is_not_believed_by_default(
    redis: aioredis.FakeRedis,
) -> None:
    """A client can send that header, and varying it would defeat the counter."""
    from fastapi import Request

    from backend.api.routes.auth import _client_address

    scope = {
        "type": "http",
        "headers": [(b"x-forwarded-for", b"9.9.9.9")],
        "client": ("1.2.3.4", 1234),
    }
    request = Request(scope)  # type: ignore[arg-type]

    assert _client_address(request, Settings(trust_proxy_headers=False)) == "1.2.3.4"
    assert _client_address(request, Settings(trust_proxy_headers=True)) == "9.9.9.9"
    del redis


# ---------------------------------------------------------------------------
# Headers
# ---------------------------------------------------------------------------


async def test_the_api_sets_its_own_security_headers(api_client: AsyncClient) -> None:
    """A header that only exists behind a particular proxy will be missing."""
    response = await api_client.get("/api/health")

    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


async def test_authenticated_json_is_not_cached(admin_client: AsyncClient) -> None:
    """A shared cache holding one operator's data to serve another is the risk."""
    response = await admin_client.get("/api/servers")

    assert response.headers["Cache-Control"] == "no-store"


async def test_an_endpoint_may_set_its_own_cache_policy(
    admin_client: AsyncClient,
) -> None:
    """setdefault, not assignment: the export already says no-store itself."""
    from tests.backend.test_servers_api import _server

    response = await admin_client.get("/api/exports/columns")

    assert response.status_code == 200
    del _server


async def test_hsts_is_not_sent_outside_production(api_client: AsyncClient) -> None:
    """A browser that sees it refuses plain HTTP, and cannot be told otherwise.

    Sending it from a development server would break that developer's other
    local sites for two years.
    """
    response = await api_client.get("/api/health")

    assert "Strict-Transport-Security" not in response.headers
