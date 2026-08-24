"""When a task should be retried, and when it must not be.

Every pipeline task carried a ``max_retries`` and none of them ever retried:
nothing called ``self.retry()``, and ``task_acks_late`` only re-queues a task
whose *worker* died, not one that raised. So the setting was decorative and a
transient database blip lost that item silently.

Retrying is not free and not always right, so this splits failures in two.

**Transient** — the operation would probably succeed if tried again: the
database was briefly unreachable, Redis dropped a connection, an upstream timed
out or returned a 5xx. Retried with exponential backoff and jitter, because a
fleet of workers retrying in lockstep is how a brief outage becomes a sustained
one.

**Permanent** — trying again cannot help, and in some cases makes things worse:
a source with no credentials, a directory that served a challenge, an
authentication rejection, a malformed row. These fail once and are recorded.
Retrying a challenge is precisely what this project promises not to do.

Anything unrecognised is treated as permanent. A retry loop on an unknown
failure is how one bad row occupies a worker for an hour.
"""

from __future__ import annotations

from asyncio import TimeoutError as AsyncTimeoutError
from typing import Any

import httpx
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy.exc import DBAPIError, OperationalError

from sources.errors import ProviderError, ProviderRateLimited, ProviderUnavailable

#: Failures worth trying again. Deliberately specific: a broad tuple here would
#: retry the permanent failures below, since most of them are also Exceptions.
TRANSIENT: tuple[type[BaseException], ...] = (
    # The database was unreachable or dropped the connection mid-statement.
    OperationalError,
    DBAPIError,
    # Redis, which backs the rate limiter, the quotas and the page cache.
    RedisConnectionError,
    RedisTimeoutError,
    # An upstream that timed out or refused the connection. Note that this does
    # not include httpx.HTTPStatusError: a 4xx is an answer, not an outage.
    httpx.TimeoutException,
    httpx.ConnectError,
    httpx.ReadError,
    httpx.RemoteProtocolError,
    AsyncTimeoutError,
    # A source that reported itself unavailable, and a rate limit — which is a
    # request to come back later rather than a refusal.
    ProviderUnavailable,
    ProviderRateLimited,
    ConnectionError,
    TimeoutError,
)

#: Applied to every pipeline task. The numbers matter less than the shape:
#: back off quickly at first, cap the wait so a retry is not scheduled beyond
#: the point anyone is still watching, and jitter so a fleet does not retry in
#: lockstep.
RETRY_POLICY: dict[str, Any] = {
    "autoretry_for": TRANSIENT,
    "retry_backoff": 5,
    "retry_backoff_max": 300,
    "retry_jitter": True,
    "max_retries": 3,
}


def policy(**overrides: Any) -> dict[str, Any]:
    """The shared policy, with a stage's own adjustments applied.

    Used rather than a copied dict so a change to the backoff reaches every
    stage, and so a stage that differs has to say so explicitly.
    """
    return {**RETRY_POLICY, **overrides}


def is_transient(error: BaseException) -> bool:
    """Whether this failure is one worth trying again.

    Exposed for the paths that catch an exception rather than letting it
    propagate — they still need to decide whether to record a permanent
    failure or leave the item for a later pass.
    """
    # A source error that has declared itself unretryable is believed, even
    # if its base class is in the transient list. The type hierarchy is the
    # primary guard — Celery matches by isinstance and never consults this —
    # but the two must not be able to disagree.
    if isinstance(error, ProviderError) and not error.retryable:
        return False

    return isinstance(error, TRANSIENT)
