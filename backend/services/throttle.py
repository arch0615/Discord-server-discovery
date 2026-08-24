"""Throttling repeated sign-in attempts.

Nginx rate limits `/api/auth/login` too, and that is the better place for it —
it costs nothing and stops the request before it reaches Python. This exists
anyway, for two reasons: the API is directly reachable in the development
stack and in any deployment that puts something other than this project's Nginx
in front of it, and a control that only works when a particular proxy is
present is one that will eventually be absent.

Two counters, deliberately different:

**Per address.** Tight. Someone trying many passwords from one place is the
attack this is for, and a legitimate person does not make thirty attempts a
minute.

**Per account.** Loose, and much longer-lived. It catches an attempt spread
across addresses, which the first counter cannot see. It is deliberately
generous, because a tight per-account limit is itself an attack: anyone could
lock a known operator out by failing to sign in as them repeatedly.

A refusal never says which counter tripped, and never says whether the account
exists. Both would tell an attacker something they did not have.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from backend.core.config import Settings
from backend.core.logging import get_logger
from backend.core.redis import increment_with_expiry, key

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ThrottleDecision:
    """Whether an attempt may proceed."""

    allowed: bool
    #: Seconds the caller should wait, for the Retry-After header.
    retry_after: int = 0


def _account_key(email: str) -> str:
    """Hash the address rather than storing it.

    A Redis instance's keyspace is readable by anything with access to it, and
    a list of the addresses that have failed to sign in is exactly the list an
    attacker would want. The hash is enough to count against.
    """
    digest = hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()
    return key("throttle", "login", "account", digest[:32])


def _address_key(address: str) -> str:
    return key("throttle", "login", "address", address)


class LoginThrottle:
    """Counts failed sign-in attempts and refuses once they pile up."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def check(self, *, email: str, address: str | None) -> ThrottleDecision:
        """Whether this attempt may proceed.

        Counts are read, not incremented: an attempt is only recorded once it
        has actually failed, so a person signing in correctly thirty times in a
        row is never throttled.

        A Redis failure allows the attempt. That is a deliberate trade — this
        is the second line of defence, Nginx is the first, and taking sign-in
        down for everyone because a cache is unreachable is the worse outcome.
        """
        from backend.core.redis import get_counter

        try:
            if address:
                attempts = await get_counter(_address_key(address))
                if attempts >= self.settings.login_max_attempts_per_address:
                    return ThrottleDecision(
                        allowed=False,
                        retry_after=self.settings.login_address_window_seconds,
                    )

            attempts = await get_counter(_account_key(email))
            if attempts >= self.settings.login_max_attempts_per_account:
                return ThrottleDecision(
                    allowed=False,
                    retry_after=self.settings.login_account_window_seconds,
                )
        except Exception as error:  # Broad: a throttle must not break sign-in.
            logger.warning(
                "Could not read the login throttle; allowing the attempt",
                extra={"error_type": type(error).__name__},
            )

        return ThrottleDecision(allowed=True)

    async def record_failure(self, *, email: str, address: str | None) -> None:
        """Count one failed attempt against both counters."""
        try:
            if address:
                await increment_with_expiry(
                    _address_key(address),
                    ttl_seconds=self.settings.login_address_window_seconds,
                )
            await increment_with_expiry(
                _account_key(email),
                ttl_seconds=self.settings.login_account_window_seconds,
            )
        except Exception as error:
            logger.warning(
                "Could not record a failed sign-in",
                extra={"error_type": type(error).__name__},
            )

    async def clear(self, *, email: str, address: str | None) -> None:
        """Forget the failures after a successful sign-in.

        Without this, someone who mistyped their password four times and then
        got it right would stay one attempt from being locked out for the rest
        of the window.
        """
        from backend.core.redis import get_client

        try:
            client = get_client()
            keys = [_account_key(email)]
            if address:
                keys.append(_address_key(address))
            await client.delete(*keys)
        except Exception as error:
            logger.info(
                "Could not clear the login throttle",
                extra={"error_type": type(error).__name__},
            )
