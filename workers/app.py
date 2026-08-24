"""The Celery application.

Run a worker with::

    uv run celery -A workers.app worker -Q discovery.search -c 2
    uv run celery -A workers.app worker -Q discord.validate -c 1

Run the scheduler with::

    uv run celery -A workers.app beat
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Coroutine
from typing import Any

from celery import Celery
from celery.signals import (
    setup_logging,
    task_postrun,
    task_prerun,
    worker_process_init,
    worker_process_shutdown,
)

from backend.core.config import Settings, get_settings
from backend.core.context import job_id_var, task_id_var, task_name_var
from backend.core.database import use_short_lived_loops
from backend.core.logging import configure_logging, get_logger
from backend.core.monitoring import configure_sentry
from workers.queues import TASK_ROUTES
from workers.schedule import build_schedule

logger = get_logger(__name__)


def _transport_options(settings: Settings) -> dict[str, Any]:
    """Broker options the URL cannot carry.

    Every kombu transport takes its own — Redis Sentinel needs a master name,
    SQS a region, the filesystem transport the directories it moves messages
    through. Malformed JSON is reported and ignored rather than raised: a
    worker that will not start because of an optional setting is worse than one
    that starts with the transport's defaults.
    """
    raw = settings.celery_broker_transport_options
    if not raw:
        return {}

    try:
        options = json.loads(raw)
    except json.JSONDecodeError as error:
        logger.error(
            "CELERY_BROKER_TRANSPORT_OPTIONS is not valid JSON; ignoring it",
            extra={"error": str(error)},
        )
        return {}

    if not isinstance(options, dict):
        logger.error("CELERY_BROKER_TRANSPORT_OPTIONS must be a JSON object; ignoring it")
        return {}

    return options


def create_celery(settings: Settings | None = None) -> Celery:
    """Build the Celery application."""
    settings = settings or get_settings()

    app = Celery("discord_workforce_discovery")

    app.conf.update(
        broker_url=settings.broker_url,
        broker_transport_options=_transport_options(settings),
        result_backend=settings.result_backend,
        result_expires=settings.celery_result_ttl_seconds,
        task_routes=TASK_ROUTES,
        task_default_queue="maintenance",
        # JSON only. Pickle would let anything able to write to the broker
        # execute code in a worker.
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        # Acknowledge after the task finishes, not on receipt: a worker killed
        # mid-task returns the task to the queue instead of losing it. The
        # trade-off is that tasks must tolerate running twice, which the
        # pipeline is written for — every stage is idempotent.
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        # One task in flight per worker process. Prefetching several lets a
        # slow task hold up the ones queued behind it on the same worker.
        worker_prefetch_multiplier=settings.celery_prefetch_multiplier,
        task_time_limit=settings.celery_task_time_limit_seconds,
        task_soft_time_limit=settings.celery_task_soft_time_limit_seconds,
        # Retry defaults live on the tasks themselves, in workers/retries.py.
        #
        # They used to be here, as a task_annotations entry matching "*", and
        # that was wrong in a way that was invisible: annotations override a
        # task's own decorator, so every stage's carefully chosen max_retries
        # was silently replaced by the global one. The Discord validator's
        # single retry — deliberate, because retrying into a per-IP rate limit
        # is how a temporary limit becomes a ban — had never taken effect.
        #
        # A ceiling still applies to anything that somehow retries without a
        # policy, but it no longer overrides a stage that chose differently.
        task_annotations={
            "*": {
                "default_retry_delay": 30,
                "retry_backoff_max": settings.celery_task_max_retries * 120,
            }
        },
        # Restart a worker process periodically. Long-lived processes holding
        # HTTP clients and browser handles accumulate memory; recycling is
        # cheaper than hunting the leak.
        worker_max_tasks_per_child=500,
        broker_connection_retry_on_startup=True,
        # Publishing happens inside API requests, where an unreachable broker
        # must surface as an error the operator can act on rather than as a
        # request that hangs. Celery's default policy spends about twenty
        # seconds backing off; this bounds it to under a second.
        task_publish_retry_policy={
            "max_retries": 2,
            "interval_start": 0.0,
            "interval_step": 0.2,
            "interval_max": 0.4,
        },
        beat_schedule=build_schedule(settings),
        # Task modules, imported when a worker boots rather than when the app
        # object is built. Autodiscovery would import them during construction,
        # and each imports celery_app from this module — a circular import that
        # only fires once a package actually contains a task module. Listing
        # them explicitly also means a module need not be named tasks.py.
        imports=(
            "workers.discovery.pipeline",
            "workers.discovery.search",
            "workers.discovery.directories",
            "workers.discovery.deduplicate",
            "workers.crawler.crawl",
            "workers.discord.extract",
            "workers.discord.validate",
            "workers.classification.classify",
            "workers.maintenance.tasks",
        ),
        # A scheduled task that could not run for longer than its own interval
        # is dropped rather than piling up. Without this, a worker outage
        # produces a thundering backlog the moment it recovers.
        beat_schedule_filename="celerybeat-schedule",
    )

    return app


celery_app = create_celery()


@setup_logging.connect
def _configure_worker_logging(**_kwargs: Any) -> None:
    """Use the application's log configuration inside workers.

    Without this, worker output is formatted differently from the API's, which
    makes correlating a failed request with the task it queued needlessly hard.
    """
    configure_logging(get_settings())


@task_prerun.connect
def _bind_task_context(
    task_id: str | None = None,
    task: Any = None,
    args: Any = None,
    kwargs: Any = None,
    **_: Any,
) -> None:
    """Put a task's identity and its job into the logging context.

    Every line a task emits — including from httpx, SQLAlchemy, and the crawler,
    none of which know what a job is — then names the run it belongs to. That
    is what makes "why did job 7 find nothing" answerable from the logs.

    The job id is read from the task's own arguments rather than threaded
    through every call: each stage already takes one, under that name.
    """
    task_id_var.set(task_id)
    task_name_var.set(getattr(task, "name", None))

    job_id = (kwargs or {}).get("job_id")
    if job_id is None and args:
        # Positionally, job_id is the argument named job_id in the signature.
        names = getattr(getattr(task, "__wrapped__", task), "__code__", None)
        if names is not None and "job_id" in names.co_varnames:
            index = names.co_varnames.index("job_id")
            if index < len(args):
                job_id = args[index]

    job_id_var.set(job_id if isinstance(job_id, int) else None)


@task_postrun.connect
def _clear_task_context(**_kwargs: Any) -> None:
    """Clear it again, so a recycled process never mislabels the next task."""
    task_id_var.set(None)
    task_name_var.set(None)
    job_id_var.set(None)


@worker_process_init.connect
def _on_worker_start(**_kwargs: Any) -> None:
    """Set a worker process up.

    Sentry is initialised per process rather than once in the parent: Celery
    forks, and an SDK initialised before the fork holds a transport whose
    background thread does not survive it.

    The database layer is told to stop pooling, because run_async below gives
    every task its own event loop and an asyncpg connection belongs to the loop
    that opened it. A pooled connection reused by a later task in a different
    loop fails with "got Future attached to a different loop" — permanently,
    since the pool keeps handing back the same dead connections.
    """
    configure_sentry(get_settings(), component="worker")
    use_short_lived_loops()
    logger.info("Worker process started", extra={"connection_pooling": False})


@worker_process_shutdown.connect
def _on_worker_stop(**_kwargs: Any) -> None:
    """Release pooled resources when a worker process exits.

    Celery recycles processes, so a worker that leaks a database pool or an
    HTTP client leaks one per recycle rather than once.
    """
    from backend.core.database import dispose_engine
    from backend.core.redis import close_client

    async def _cleanup() -> None:
        await dispose_engine()
        await close_client()

    try:
        run_async(_cleanup())
    except Exception as error:  # Shutdown must not fail loudly.
        logger.info("Worker cleanup incomplete", extra={"error_type": type(error).__name__})


def run_async[T](coro: Coroutine[Any, Any, T] | Awaitable[T]) -> T:
    """Run an async operation from inside a synchronous Celery task.

    The whole data layer is async and Celery's task API is not, so every task
    crosses that boundary exactly here.

    A fresh event loop per task rather than a shared one: a loop reused across
    tasks accumulates the connections and clients created inside it, and one
    task leaving a loop in a bad state would take the worker's remaining tasks
    with it.
    """
    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(coro)
    finally:
        try:
            _cancel_pending(loop)
            loop.run_until_complete(loop.shutdown_asyncgens())
        finally:
            asyncio.set_event_loop(None)
            loop.close()


def _cancel_pending(loop: asyncio.AbstractEventLoop) -> None:
    """Cancel anything still running before closing the loop.

    Closing a loop with pending tasks emits warnings and can leave sockets
    open; cancelling first makes shutdown deterministic.
    """
    pending = [task for task in asyncio.all_tasks(loop) if not task.done()]
    if not pending:
        return

    for task in pending:
        task.cancel()
    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
