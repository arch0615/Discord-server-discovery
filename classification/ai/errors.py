"""Classifier failures.

Split the same way source errors are: by whether retrying could plausibly help.
"""

from __future__ import annotations

from datetime import timedelta


class ClassifierError(Exception):
    """Base class for classification failures."""

    retryable: bool = False

    def __init__(self, message: str, *, provider: str | None = None) -> None:
        self.provider = provider
        super().__init__(message)


class ClassifierUnavailable(ClassifierError):
    """The provider could not be reached, or returned a server error."""

    retryable = True


class ClassifierRateLimited(ClassifierError):
    """The provider asked us to slow down."""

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


class ClassifierAuthError(ClassifierError):
    """Credentials are missing, wrong, or rejected."""

    retryable = False


class ClassifierNotConfigured(ClassifierError):
    """No API key is set.

    Distinct from an auth error: nothing is broken, the classifier simply was
    not set up, and the pipeline should fall back to keyword scoring rather
    than record a failure.
    """

    retryable = False


class ClassifierBudgetExceeded(ClassifierError):
    """A configured spend ceiling has been reached (use case UC-94)."""

    retryable = False
