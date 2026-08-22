"""Discord invite validation (use cases UC-17, UC-18, UC-53).

Nothing here calls Discord. Every test uses a mock transport, because a suite
that hits a live rate-limited API is both flaky and a way to get an IP blocked.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from backend.core.config import Settings
from backend.core.enums import InviteStatus, SourceStatus
from sources.discord.validator import (
    DISCORD_TARGET,
    DiscordInviteValidator,
    estimate_daily_requests,
    next_check_at,
    parse_invite_payload,
)
from sources.rate_limit import RateLimitPolicy

INVITE_PAYLOAD: dict[str, Any] = {
    "code": "abc123",
    "approximate_member_count": 48231,
    "approximate_presence_count": 3120,
    "expires_at": "2026-12-31T23:59:59+00:00",
    "guild": {
        "id": "123456789012345678",
        "name": "Warehouse Workers Hub",
        "description": "A community for distribution centre staff.",
        "icon": "abcdef0123456789",
        "vanity_url_code": "warehouse",
    },
    "inviter": {"id": "999", "username": "someone"},
}


def _settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "discord_validation_requests_per_minute": 6000,
        "discord_validation_daily_limit": 0,
        "discord_validation_timeout_seconds": 5,
    }
    return Settings(**(base | overrides))


def _validator(handler: Any, *, settings: Settings | None = None) -> DiscordInviteValidator:
    resolved = settings or _settings()
    validator = DiscordInviteValidator(
        settings=resolved,
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    validator.default_policy = RateLimitPolicy(
        requests_per_minute=6000,
        max_retries=2,
        base_backoff=timedelta(milliseconds=1),
        jitter=0.0,
    )
    validator.rate_limiter.configure(DISCORD_TARGET, validator.default_policy)
    return validator


# ---------------------------------------------------------------------------
# Status mapping
# ---------------------------------------------------------------------------


async def test_a_live_invite_is_valid() -> None:
    validator = _validator(lambda request: httpx.Response(200, json=INVITE_PAYLOAD))

    result = await validator.validate("abc123")

    assert result.status is InviteStatus.VALID
    assert result.metadata is not None
    assert result.metadata.name == "Warehouse Workers Hub"


async def test_an_unknown_invite_is_expired() -> None:
    """Discord returns 404 for both gone and never-existed."""
    validator = _validator(
        lambda request: httpx.Response(404, json={"message": "Unknown Invite"})
    )

    result = await validator.validate("gone999")

    assert result.status is InviteStatus.EXPIRED


async def test_discord_being_down_does_not_mark_an_invite_invalid() -> None:
    """An outage says nothing about the invite; marking it invalid would
    delete a working community from the results."""
    validator = _validator(lambda request: httpx.Response(503))

    result = await validator.validate("abc123")

    assert result.status is InviteStatus.UNAVAILABLE
    assert result.status is not InviteStatus.INVALID


async def test_a_timeout_is_unavailable_not_invalid() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("slow", request=request)

    validator = _validator(handler)
    result = await validator.validate("abc123")

    assert result.status is InviteStatus.UNAVAILABLE


async def test_a_malformed_response_is_unavailable() -> None:
    validator = _validator(lambda request: httpx.Response(200, text="not json"))

    result = await validator.validate("abc123")

    assert result.status is InviteStatus.UNAVAILABLE


# ---------------------------------------------------------------------------
# Rate limiting — the largest operational risk in the system
# ---------------------------------------------------------------------------


async def test_a_429_pauses_every_subsequent_check() -> None:
    """Discord's limit is per-IP, so one worker being told to stop means all
    of them must."""
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(429, json={"retry_after": 30.0, "global": True})

    validator = _validator(handler)
    first = await validator.validate("one")
    second = await validator.validate("two")

    assert first.skipped is True
    assert second.skipped is True
    # The second never reached Discord: the block was already in place.
    assert calls == 1
    assert validator.rate_limiter.blocked_for(DISCORD_TARGET) > 25


async def test_a_rate_limited_invite_is_not_given_a_status_it_did_not_earn() -> None:
    validator = _validator(lambda request: httpx.Response(429, json={"retry_after": 30.0}))

    result = await validator.validate("abc123")

    assert result.skipped is True
    assert result.status is InviteStatus.UNKNOWN
    assert result.status is not InviteStatus.EXPIRED


async def test_retry_after_is_read_from_the_body() -> None:
    validator = _validator(lambda request: httpx.Response(429, json={"retry_after": 12.5}))

    await validator.validate("abc123")

    blocked = validator.rate_limiter.blocked_for(DISCORD_TARGET)
    assert 10 < blocked <= 13


async def test_retry_after_falls_back_to_the_header() -> None:
    validator = _validator(lambda request: httpx.Response(429, headers={"Retry-After": "20"}))

    await validator.validate("abc123")

    assert validator.rate_limiter.blocked_for(DISCORD_TARGET) > 15


async def test_an_unparseable_retry_after_backs_off_conservatively() -> None:
    """Guessing short is how a temporary limit becomes a ban."""
    validator = _validator(lambda request: httpx.Response(429, text="rate limited"))

    await validator.validate("abc123")

    assert validator.rate_limiter.blocked_for(DISCORD_TARGET) >= 55


async def test_every_invite_shares_one_rate_limit_bucket() -> None:
    """Keying per invite would let a thousand lookups go out at once."""
    validator = _validator(lambda request: httpx.Response(200, json=INVITE_PAYLOAD))

    assert validator.target == DISCORD_TARGET


async def test_the_daily_limit_stops_further_checks() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=INVITE_PAYLOAD)

    validator = _validator(handler, settings=_settings(discord_validation_daily_limit=2))

    await validator.validate("one")
    await validator.validate("two")
    third = await validator.validate("three")

    assert calls == 2
    assert third.skipped is True


async def test_health_reports_rate_limited_while_blocked() -> None:
    validator = _validator(lambda request: httpx.Response(429, json={"retry_after": 60.0}))
    await validator.validate("abc123")

    health = await validator.health_check()

    assert health.status is SourceStatus.RATE_LIMITED


async def test_health_check_spends_no_quota() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=INVITE_PAYLOAD)

    validator = _validator(handler)
    await validator.health_check()

    assert calls == 0


# ---------------------------------------------------------------------------
# Metadata — public, community-level only
# ---------------------------------------------------------------------------


def test_public_community_metadata_is_read() -> None:
    metadata = parse_invite_payload(INVITE_PAYLOAD)

    assert metadata.guild_id == "123456789012345678"
    assert metadata.name == "Warehouse Workers Hub"
    assert metadata.description == "A community for distribution centre staff."
    assert metadata.member_count == 48231
    assert metadata.online_count == 3120
    assert metadata.icon_url is not None
    assert "123456789012345678" in metadata.icon_url


def test_the_inviter_is_deliberately_ignored() -> None:
    """This system stores communities, not people."""
    metadata = parse_invite_payload(INVITE_PAYLOAD)

    assert not hasattr(metadata, "inviter")
    assert "someone" not in str(metadata)


def test_absent_counts_are_null_not_zero() -> None:
    """A server of unknown size and a server with no members are different
    facts, and conflating them drops valid communities from size filters."""
    payload = {"code": "x", "guild": {"id": "1", "name": "No counts"}}

    metadata = parse_invite_payload(payload)

    assert metadata.member_count is None
    assert metadata.online_count is None


def test_a_payload_without_a_guild_does_not_crash() -> None:
    metadata = parse_invite_payload({"code": "x"})

    assert metadata.guild_id is None
    assert metadata.name is None


def test_a_guild_without_an_icon_has_no_icon_url() -> None:
    payload = {"code": "x", "guild": {"id": "1", "name": "No icon"}}

    assert parse_invite_payload(payload).icon_url is None


def test_an_expiry_timestamp_is_parsed() -> None:
    metadata = parse_invite_payload(INVITE_PAYLOAD)

    assert metadata.expires_at is not None
    assert metadata.expires_at.year == 2026


def test_a_null_expiry_means_the_invite_does_not_expire() -> None:
    payload = {**INVITE_PAYLOAD, "expires_at": None}

    assert parse_invite_payload(payload).expires_at is None


# ---------------------------------------------------------------------------
# Revalidation cadence (use case UC-53)
# ---------------------------------------------------------------------------


def test_valid_invites_are_rechecked_rarely() -> None:
    """Most valid invites stay valid; daily rechecks would be tens of
    thousands of requests a day for almost no new information."""
    settings = Settings(revalidate_valid_after_days=14)
    now = datetime.now(UTC)

    due = next_check_at(InviteStatus.VALID, settings=settings, now=now)

    assert due == now + timedelta(days=14)


def test_unknown_results_are_retried_soon() -> None:
    """The cause is usually transient."""
    settings = Settings(revalidate_unknown_after_days=1)
    now = datetime.now(UTC)

    tomorrow = now + timedelta(days=1)
    assert next_check_at(InviteStatus.UNKNOWN, settings=settings, now=now) == tomorrow
    assert next_check_at(InviteStatus.UNAVAILABLE, settings=settings, now=now) == tomorrow


def test_repeatedly_invalid_invites_are_eventually_left_alone() -> None:
    settings = Settings(revalidate_invalid_max_attempts=3)

    assert next_check_at(InviteStatus.INVALID, attempts=0, settings=settings) is not None
    assert next_check_at(InviteStatus.INVALID, attempts=3, settings=settings) is None


def test_invalid_retries_back_off() -> None:
    settings = Settings(revalidate_invalid_max_attempts=5)
    now = datetime.now(UTC)

    first = next_check_at(InviteStatus.INVALID, attempts=0, settings=settings, now=now)
    third = next_check_at(InviteStatus.INVALID, attempts=2, settings=settings, now=now)

    assert first is not None and third is not None
    assert third > first


@pytest.mark.parametrize(
    ("invites", "cycle_days", "expected_per_day"),
    [(10_000, 14, 714), (10_000, 1, 10_000), (1_000, 14, 71)],
)
def test_the_revalidation_cost_can_be_reasoned_about_in_advance(
    invites: int, cycle_days: int, expected_per_day: int
) -> None:
    """The difference between a fourteen-day and a one-day cycle at ten
    thousand invites is the difference between sustainable and blocked."""
    settings = Settings(revalidate_valid_after_days=cycle_days)

    per_day = estimate_daily_requests(invites, settings)

    assert round(per_day) == expected_per_day
