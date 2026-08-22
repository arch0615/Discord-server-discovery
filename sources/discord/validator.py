"""Checking whether a public Discord invite still works.

This is the most operationally sensitive part of the system. The database is
designed to hold ten thousand communities on a recurring revalidation schedule,
which is a lot of requests to one service, and Discord rate limits firmly. An
over-eager setting here does not degrade the product — it gets the deployment's
IP blocked and stops discovery entirely.

Three things follow from that:

* **A dedicated limiter**, separate from the crawler's, set conservatively.
* **A global pause on 429.** Discord's rate limit is per-IP, so one worker being
  told to slow down means all of them must, not just the one that asked.
* **A daily ceiling**, so a runaway sweep cannot spend the day's goodwill in an
  hour.

Only publicly available invite metadata is read: the guild's name, description,
icon, and approximate counts, as Discord itself returns them for an invite.
Nothing here joins a server, reads a channel, or enumerates members.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from backend.core.config import Settings, get_settings
from backend.core.enums import InviteStatus, SourceStatus
from backend.core.logging import get_logger
from sources.base import ProviderHealth, RateLimitedClient
from sources.errors import ProviderQuotaExceeded, ProviderRateLimited, ProviderUnavailable
from sources.http import build_client, default_headers
from sources.quota import DailyQuota
from sources.rate_limit import RateLimiter, RateLimitPolicy

logger = get_logger(__name__)

#: One limiter key for all Discord traffic. Discord's limits are per-IP, so
#: keying per invite would let a thousand lookups go out at once and defeat the
#: whole mechanism.
DISCORD_TARGET = "discord-api"

CDN_BASE = "https://cdn.discordapp.com"


@dataclass(frozen=True, slots=True)
class InviteMetadata:
    """Public metadata Discord exposes for an invite.

    Counts are ``None`` when Discord did not report them — never zero. A server
    with an unknown size and a server with no members are different facts, and
    conflating them silently drops valid communities from size filters
    (use case UC-31).
    """

    guild_id: str | None = None
    name: str | None = None
    description: str | None = None
    icon_url: str | None = None
    member_count: int | None = None
    online_count: int | None = None
    #: When Discord says the invite expires, if it says.
    expires_at: datetime | None = None
    #: Vanity code, when the guild has one.
    vanity_url_code: str | None = None


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """The outcome of checking one invite."""

    invite_code: str
    status: InviteStatus
    metadata: InviteMetadata | None = None
    checked_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    error: str | None = None
    #: Set when the check was refused before reaching Discord, so a caller can
    #: tell "we did not ask" from "Discord said no".
    skipped: bool = False


class DiscordInviteValidator(RateLimitedClient):
    """Resolves public Discord invites.

    Not a discovery source — it finds nothing — but it makes outbound calls
    that need the same rate limiting and retry treatment, so it shares that
    machinery rather than pretending to be one.
    """

    name = "discord"
    #: Every Discord call queues behind one bucket. Discord's limits are
    #: per-IP, so keying per invite would let a thousand lookups go out at once
    #: and defeat the mechanism entirely.
    limiter_key = DISCORD_TARGET

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        rate_limiter: RateLimiter | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.default_policy = RateLimitPolicy(
            requests_per_minute=self.settings.discord_validation_requests_per_minute,
            max_concurrent=self.settings.discord_validation_max_concurrent,
            max_retries=2,
            base_backoff=timedelta(seconds=5),
            max_backoff=timedelta(seconds=60),
        )

        super().__init__(rate_limiter)

        self.quota = DailyQuota(limit=self.settings.discord_validation_daily_limit)
        self._client = client
        self._owns_client = client is None

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = build_client(
                timeout_seconds=self.settings.discord_validation_timeout_seconds,
                settings=self.settings,
            )
        return self._client

    def _headers(self) -> dict[str, str]:
        headers = {**default_headers(self.settings), "Accept": "application/json"}
        if self.settings.discord_bot_token:
            headers["Authorization"] = f"Bot {self.settings.discord_bot_token}"
        return headers

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None
        return None

    async def health_check(self) -> ProviderHealth:
        """Report state without spending a request against the limit."""
        blocked = self.rate_limiter.blocked_for(DISCORD_TARGET)
        if blocked > 0:
            return ProviderHealth(
                name=self.name,
                status=SourceStatus.RATE_LIMITED,
                detail=f"Discord rate limit active for another {blocked:.0f}s",
            )

        if not self.quota.unlimited and self.quota.remaining() == 0:
            return ProviderHealth(
                name=self.name,
                status=SourceStatus.RATE_LIMITED,
                detail=f"Daily validation limit of {self.quota.limit} reached",
            )

        failures = self.rate_limiter.failure_count(DISCORD_TARGET)
        if failures >= 5:
            return ProviderHealth(
                name=self.name,
                status=SourceStatus.DEGRADED,
                detail=f"{failures} consecutive validation failures",
            )

        remaining = self.quota.remaining()
        return ProviderHealth(
            name=self.name,
            status=SourceStatus.HEALTHY,
            detail=(
                "unlimited checks remaining today"
                if remaining < 0
                else f"{remaining} checks remaining today"
            ),
        )

    async def validate(self, invite_code: str) -> ValidationResult:
        """Check one invite.

        Never raises. Every outcome — including being rate limited or out of
        quota — comes back as a result, because a validation worker processing a
        batch must record what happened to each invite rather than lose the
        batch to one failure.
        """
        blocked = self.rate_limiter.blocked_for(DISCORD_TARGET)
        if blocked > 0:
            # Discord told us to stop. Asking anyway is what escalates a
            # temporary limit into a ban, so the invite is left for later
            # rather than marked with a status it did not earn.
            return ValidationResult(
                invite_code=invite_code,
                status=InviteStatus.UNKNOWN,
                skipped=True,
                error=f"Rate limited; retrying in {blocked:.0f}s",
            )

        if self.quota.would_exceed():
            return ValidationResult(
                invite_code=invite_code,
                status=InviteStatus.UNKNOWN,
                skipped=True,
                error=f"Daily validation limit of {self.quota.limit} reached",
            )

        try:
            payload, status_code = await self._guarded(
                "validate", lambda: self._fetch(invite_code)
            )
        except ProviderRateLimited as error:
            return ValidationResult(
                invite_code=invite_code,
                status=InviteStatus.UNKNOWN,
                skipped=True,
                error=str(error),
            )
        except ProviderQuotaExceeded as error:
            return ValidationResult(
                invite_code=invite_code,
                status=InviteStatus.UNKNOWN,
                skipped=True,
                error=str(error),
            )
        except ProviderUnavailable as error:
            # Discord being unreachable says nothing about the invite. Marking
            # it invalid would delete a working community from the results.
            return ValidationResult(
                invite_code=invite_code,
                status=InviteStatus.UNAVAILABLE,
                error=str(error),
            )

        self.quota.consume()

        if status_code == 404:
            # Discord does not distinguish "never existed" from "expired" here.
            # Expired is the more useful reading for a discovered invite, and
            # the server record survives either way (use case UC-62).
            return ValidationResult(invite_code=invite_code, status=InviteStatus.EXPIRED)

        if status_code != 200 or payload is None:
            return ValidationResult(
                invite_code=invite_code,
                status=InviteStatus.UNKNOWN,
                error=f"Unexpected status {status_code}",
            )

        return ValidationResult(
            invite_code=invite_code,
            status=InviteStatus.VALID,
            metadata=parse_invite_payload(payload),
        )

    async def _fetch(self, invite_code: str) -> tuple[dict[str, Any] | None, int]:
        """One lookup. Translates transport and status codes into our errors."""
        url = f"{self.settings.discord_api_base_url}/invites/{invite_code}"

        try:
            response = await self._http().get(
                url,
                headers=self._headers(),
                params={"with_counts": "true", "with_expiration": "true"},
            )
        except httpx.TimeoutException as error:
            raise ProviderUnavailable("Discord timed out.", provider=self.name) from error
        except httpx.HTTPError as error:
            raise ProviderUnavailable(
                "Could not reach Discord.", provider=self.name
            ) from error

        if response.status_code == 429:
            retry_after = _discord_retry_after(response)
            is_global = _is_global_limit(response)
            # A global limit applies to the whole IP, so every worker must
            # stop, not only the one that was told to.
            logger.warning(
                "Discord rate limited us",
                extra={
                    "retry_after_seconds": retry_after.total_seconds(),
                    "global_limit": is_global,
                },
            )
            raise ProviderRateLimited(
                "Discord rate limit reached.",
                provider=self.name,
                retry_after=retry_after,
            )

        if response.status_code == 404:
            return None, 404

        if response.status_code >= 500:
            raise ProviderUnavailable(
                f"Discord returned {response.status_code}.", provider=self.name
            )

        if response.status_code != 200:
            return None, response.status_code

        try:
            payload = response.json()
        except ValueError as error:
            raise ProviderUnavailable(
                "Discord returned a malformed response.", provider=self.name
            ) from error

        return (payload if isinstance(payload, dict) else None), 200


def parse_invite_payload(payload: dict[str, Any]) -> InviteMetadata:
    """Read the public metadata out of an invite response.

    Only community-level fields are taken. The payload also carries an inviter
    object; it is deliberately ignored, because this system stores communities,
    not people.
    """
    guild = payload.get("guild") or {}
    if not isinstance(guild, dict):
        guild = {}

    guild_id = guild.get("id")
    icon_hash = guild.get("icon")
    icon_url = (
        f"{CDN_BASE}/icons/{guild_id}/{icon_hash}.png?size=128"
        if guild_id and icon_hash
        else None
    )

    return InviteMetadata(
        guild_id=str(guild_id) if guild_id else None,
        name=guild.get("name"),
        description=guild.get("description"),
        icon_url=icon_url,
        member_count=_optional_int(payload.get("approximate_member_count")),
        online_count=_optional_int(payload.get("approximate_presence_count")),
        expires_at=_parse_timestamp(payload.get("expires_at")),
        vanity_url_code=guild.get("vanity_url_code"),
    )


def _optional_int(value: Any) -> int | None:
    """Keep an absent count as None rather than coercing it to zero."""
    if value is None:
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _discord_retry_after(response: httpx.Response) -> timedelta:
    """How long Discord asked us to wait.

    Discord reports this in the body and in headers, in seconds. When neither
    parses, a conservative default is used — guessing short is how a temporary
    limit becomes a ban.
    """
    default = timedelta(seconds=60)

    try:
        body = response.json()
        if isinstance(body, dict) and "retry_after" in body:
            return timedelta(seconds=max(1.0, float(body["retry_after"])))
    except (ValueError, TypeError):
        pass

    for header in ("Retry-After", "X-RateLimit-Reset-After"):
        raw = response.headers.get(header)
        if raw:
            try:
                return timedelta(seconds=max(1.0, float(raw)))
            except ValueError:
                continue

    return default


def _is_global_limit(response: httpx.Response) -> bool:
    """Whether the limit applies to the whole IP rather than one route."""
    if response.headers.get("X-RateLimit-Global", "").lower() == "true":
        return True
    try:
        body = response.json()
    except (ValueError, TypeError):
        return False
    return bool(isinstance(body, dict) and body.get("global"))


def next_check_at(
    status: InviteStatus,
    *,
    attempts: int = 0,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> datetime | None:
    """When an invite should next be rechecked, or None to stop checking.

    Tiered rather than uniform (use case UC-53). Rechecking ten thousand valid
    invites daily would be tens of thousands of requests a day for almost no
    new information; most valid invites stay valid. An unknown result is
    retried soon because the cause is usually transient, and a repeatedly
    invalid invite is eventually left alone rather than retried forever.
    """
    settings = settings or get_settings()
    moment = now or datetime.now(UTC)

    if status is InviteStatus.VALID:
        return moment + timedelta(days=settings.revalidate_valid_after_days)

    if status is InviteStatus.EXPIRED:
        return moment + timedelta(days=settings.revalidate_expired_after_days)

    if status in {InviteStatus.UNKNOWN, InviteStatus.UNAVAILABLE}:
        return moment + timedelta(days=settings.revalidate_unknown_after_days)

    # InviteStatus.INVALID — the remaining member. Repeatedly invalid invites
    # are eventually left alone rather than retried forever.
    if attempts >= settings.revalidate_invalid_max_attempts:
        return None
    # Back off between attempts rather than retrying at a fixed cadence.
    return moment + timedelta(days=2**attempts)


def estimate_daily_requests(invite_count: int, settings: Settings | None = None) -> float:
    """Requests per day a steady-state revalidation sweep would cost.

    Exists so the cadence can be reasoned about rather than discovered in
    production. At ten thousand invites on a fourteen-day cycle this is roughly
    seven hundred a day; at a one-day cycle it would be ten thousand, which is
    the difference between sustainable and blocked.
    """
    settings = settings or get_settings()
    days = max(1, settings.revalidate_valid_after_days)
    return invite_count / days
