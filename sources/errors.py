"""Errors a source adapter can raise.

The distinction that matters is *retryable* versus *not*. A rate limit clears;
a bad API key does not. Treating them alike either hammers a provider that has
asked us to stop, or gives up on a transient failure.
"""

from __future__ import annotations

from datetime import timedelta


class ProviderError(Exception):
    """Base class for source adapter failures."""

    #: Whether retrying the same request could plausibly succeed.
    retryable: bool = False

    def __init__(self, message: str, *, provider: str | None = None) -> None:
        self.provider = provider
        super().__init__(message)


class ProviderUnavailable(ProviderError):
    """The provider could not be reached, or returned a server error."""

    retryable = True


class ProviderRateLimited(ProviderError):
    """The provider asked us to slow down.

    ``retry_after`` carries the provider's own instruction when it gave one.
    Honouring it is not optional politeness — ignoring it is what turns a
    temporary limit into a ban.
    """

    retryable = True

    def __init__(
        self,
        message: str,
        *,
        provider: str | None = None,
        retry_after: timedelta | None = None,
    ) -> None:
        self.retry_after = retry_after
        super().__init__(message, provider=provider)


class ProviderQuotaExceeded(ProviderError):
    """A configured or billed quota is spent.

    Not retryable within the period: retrying either costs money or fails
    identically until the quota resets (use case UC-93).
    """

    retryable = False


class ProviderAuthError(ProviderError):
    """Credentials are missing, wrong, or rejected."""

    retryable = False


class ProviderNotConfigured(ProviderError):
    """The provider has no credentials configured.

    Distinct from an auth error: nothing is broken, the provider simply was not
    set up, and a discovery job should skip it rather than report a failure.
    """

    retryable = False
