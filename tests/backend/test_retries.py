"""When a task retries, and when it must not.

Every pipeline task carried a max_retries and none of them ever retried:
nothing called self.retry(), and task_acks_late only re-queues a task whose
worker died, not one that raised. These are the tests that keep that from
being true again.
"""

from __future__ import annotations

import httpx
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import OperationalError

from sources.directory.base import DirectoryBlocked
from sources.errors import (
    ProviderAuthError,
    ProviderNotConfigured,
    ProviderQuotaExceeded,
    ProviderRateLimited,
    ProviderUnavailable,
)
from workers.retries import RETRY_POLICY, is_transient, policy


def _tasks() -> dict[str, object]:
    import workers.classification.classify
    import workers.crawler.crawl
    import workers.discord.extract
    import workers.discord.validate
    import workers.discovery.deduplicate
    import workers.discovery.directories
    import workers.discovery.pipeline
    import workers.discovery.search  # noqa: F401
    from workers.app import celery_app

    return {
        name: task for name, task in celery_app.tasks.items() if not name.startswith("celery.")
    }


# ---------------------------------------------------------------------------
# What counts as worth retrying
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [
        OperationalError("SELECT 1", {}, Exception("connection refused")),
        RedisConnectionError("redis is gone"),
        httpx.TimeoutException("timed out"),
        httpx.ConnectError("refused"),
        ProviderUnavailable("upstream is down", provider="brave"),
        ProviderRateLimited("slow down", provider="reddit"),
        TimeoutError(),
    ],
)
def test_a_transient_failure_is_retried(error: BaseException) -> None:
    """These would probably succeed on a second attempt."""
    assert is_transient(error) is True


@pytest.mark.parametrize(
    "error",
    [
        # No credentials. A retry cannot conjure them.
        ProviderNotConfigured("no api key", provider="reddit"),
        # The site served an anti-abuse challenge. Retrying is exactly what
        # this project promises not to do.
        DirectoryBlocked("challenge served", provider="discords_com"),
        # The key was rejected. Hammering it is how a key gets revoked.
        ProviderAuthError("rejected", provider="brave"),
        # The day's budget is spent; another attempt spends more of nothing.
        ProviderQuotaExceeded("daily limit reached", provider="brave"),
        # Our own bug.
        ValueError("malformed row"),
        KeyError("missing"),
    ],
)
def test_a_permanent_failure_is_not_retried(error: BaseException) -> None:
    assert is_transient(error) is False


def test_an_http_status_error_is_not_transient() -> None:
    """A 4xx is an answer, not an outage."""
    request = httpx.Request("GET", "https://example.test")
    response = httpx.Response(404, request=request)

    error = httpx.HTTPStatusError("not found", request=request, response=response)

    assert is_transient(error) is False


def test_an_unrecognised_failure_is_treated_as_permanent() -> None:
    """A retry loop on an unknown failure occupies a worker for an hour."""

    class Novel(Exception):
        pass

    assert is_transient(Novel()) is False


# ---------------------------------------------------------------------------
# The policy as applied
# ---------------------------------------------------------------------------


def test_the_policy_actually_retries() -> None:
    """autoretry_for is what makes a retry happen without self.retry()."""
    assert RETRY_POLICY["autoretry_for"]
    assert RETRY_POLICY["max_retries"] >= 1


def test_backoff_is_jittered() -> None:
    """A fleet retrying in lockstep turns a brief outage into a sustained one."""
    assert RETRY_POLICY["retry_jitter"] is True
    assert RETRY_POLICY["retry_backoff_max"] > RETRY_POLICY["retry_backoff"]


def test_a_stage_can_override_without_losing_the_rest() -> None:
    adjusted = policy(max_retries=1)

    assert adjusted["max_retries"] == 1
    assert adjusted["autoretry_for"] == RETRY_POLICY["autoretry_for"]
    assert adjusted["retry_jitter"] is True


def test_every_pipeline_task_can_retry_a_transient_failure() -> None:
    """A stage with no autoretry_for loses its item to a momentary blip."""
    exempt = {
        # Fan-out and sweep tasks: they only enqueue other tasks, and each of
        # those carries its own policy.
        "workers.discovery.browse_all_directories",
        "workers.discovery.deduplicate.sweep",
        "workers.discovery.finalise_jobs",
        "workers.discovery.start",
        "workers.classification.classify_unscored",
        "workers.discord.revalidate.due",
        "workers.crawler.outcome_counts",
    }

    missing = [
        name
        for name, task in _tasks().items()
        if not name.startswith("workers.maintenance.")
        and name not in exempt
        and not getattr(task, "autoretry_for", None)
    ]

    assert missing == [], f"These stages cannot retry anything: {missing}"


def test_a_stages_own_retry_limit_is_the_one_that_applies() -> None:
    """The global task_annotations used to override every decorator silently.

    The Discord validator's single retry is deliberate — retrying into a
    per-IP rate limit is how a temporary limit becomes a ban — and it had
    never taken effect.
    """
    tasks = _tasks()

    assert tasks["workers.discord.validate.invite"].max_retries == 1
    assert tasks["workers.discovery.search.run_query"].max_retries == 2
    assert tasks["workers.crawler.fetch_page"].max_retries == 3


def test_the_discord_validator_waits_a_long_time_before_retrying() -> None:
    """Its budget is per IP and shared; a quick retry spends someone else's."""
    assert _tasks()["workers.discord.validate.invite"].retry_backoff >= 60


def test_a_blocked_directory_is_not_a_kind_of_outage() -> None:
    """The class hierarchy is what Celery consults, not the retryable flag.

    While DirectoryBlocked inherited from ProviderUnavailable, autoretry_for
    matched it by isinstance and retried a site that had served an anti-abuse
    challenge — regardless of retryable = False. This is the guard against
    that returning.
    """
    from sources.errors import ProviderUnavailable

    assert not issubclass(DirectoryBlocked, ProviderUnavailable)
    assert DirectoryBlocked not in RETRY_POLICY["autoretry_for"]
    assert not any(
        issubclass(DirectoryBlocked, transient) for transient in RETRY_POLICY["autoretry_for"]
    )


def test_no_unretryable_provider_error_is_reachable_through_the_policy() -> None:
    """Every error that says it is permanent must be permanent in practice."""
    from sources.errors import ProviderError

    def descendants(cls: type) -> list[type]:
        found = [cls]
        for sub in cls.__subclasses__():
            found.extend(descendants(sub))
        return found

    # Import the modules that define subclasses, so they are registered.
    import sources.directory.base  # noqa: F401

    wrongly_retryable = [
        error.__name__
        for error in descendants(ProviderError)
        if not error.retryable
        and any(issubclass(error, t) for t in RETRY_POLICY["autoretry_for"])
    ]

    assert wrongly_retryable == [], (
        f"These declare themselves permanent but would be auto-retried: {wrongly_retryable}"
    )
