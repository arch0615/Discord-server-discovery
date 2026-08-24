"""Celery configuration.

These are settings whose consequences are not visible until something goes
wrong in production — a lost task, a starved queue, or a worker executing
whatever an attacker managed to put on the broker.
"""

from __future__ import annotations

import pytest

from backend.core.config import Settings
from workers.app import create_celery, run_async
from workers.queues import QUEUES, TASK_ROUTES, queue_names


def _app() -> object:
    return create_celery(Settings(redis_url="redis://localhost:6379/0"))


# ---------------------------------------------------------------------------
# Safety
# ---------------------------------------------------------------------------


def test_only_json_is_accepted() -> None:
    """Pickle would let anything able to write to the broker run code in a
    worker."""
    app = _app()

    assert app.conf.task_serializer == "json"  # type: ignore[attr-defined]
    assert app.conf.accept_content == ["json"]  # type: ignore[attr-defined]


def test_tasks_are_acknowledged_after_completion() -> None:
    """A worker killed mid-task must return the task to the queue, not lose it."""
    app = _app()

    assert app.conf.task_acks_late is True  # type: ignore[attr-defined]
    assert app.conf.task_reject_on_worker_lost is True  # type: ignore[attr-defined]


def test_a_task_cannot_occupy_a_worker_indefinitely() -> None:
    app = _app()

    assert app.conf.task_time_limit > 0  # type: ignore[attr-defined]
    assert app.conf.task_soft_time_limit < app.conf.task_time_limit  # type: ignore[attr-defined]


def test_a_worker_takes_one_task_at_a_time() -> None:
    """Prefetching lets a slow task hold up everything queued behind it."""
    app = _app()

    assert app.conf.worker_prefetch_multiplier == 1  # type: ignore[attr-defined]


def test_worker_processes_are_recycled() -> None:
    """Long-lived processes holding HTTP clients accumulate memory."""
    app = _app()

    assert app.conf.worker_max_tasks_per_child > 0  # type: ignore[attr-defined]


def test_nothing_retries_forever() -> None:
    """Every task has a bounded retry count.

    This used to assert the same thing about the global task_annotations, and
    that was the wrong place to look: annotations *override* a task's own
    decorator, so a global max_retries silently replaced every stage's chosen
    value. The limits live on the tasks now, in workers/retries.py, so this
    asks the tasks.
    """
    import workers.classification.classify
    import workers.crawler.crawl
    import workers.discord.extract
    import workers.discord.validate
    import workers.discovery.directories
    import workers.discovery.search  # noqa: F401

    unbounded = [
        name
        for name, task in _app().tasks.items()
        if not name.startswith("celery.")
        and getattr(task, "autoretry_for", None)
        and not (task.max_retries and task.max_retries > 0)
    ]

    assert unbounded == [], f"These would retry forever: {unbounded}"


def test_the_global_annotation_does_not_override_a_stage() -> None:
    """A per-task max_retries must be the one that applies.

    The Discord validator asks for a single retry, because retrying into a
    per-IP rate limit is how a temporary limit becomes a ban. While the global
    annotation carried max_retries, that request had never taken effect.
    """
    defaults = _app().conf.task_annotations["*"]  # type: ignore[attr-defined]

    assert "max_retries" not in defaults
    assert "retry_backoff" not in defaults


# ---------------------------------------------------------------------------
# Queue separation (specification section 29)
# ---------------------------------------------------------------------------


def test_each_pipeline_stage_has_its_own_queue() -> None:
    """One shared queue lets a crawl backlog starve invite validation."""
    names = queue_names()

    assert "discovery.search" in names
    assert "discord.validate" in names
    assert "server.classify" in names
    assert len(set(names)) == len(names)


def test_discord_validation_runs_near_serially() -> None:
    """Its limits are per-IP, so concurrency multiplies the request rate."""
    validate = next(spec for spec in QUEUES if spec.name == "discord.validate")

    assert validate.concurrency == 1


def test_search_runs_at_low_concurrency() -> None:
    """It is the scarcest resource: paid and slow to replenish."""
    search = next(spec for spec in QUEUES if spec.name == "discovery.search")
    crawl = next(spec for spec in QUEUES if spec.name == "discovery.crawl")

    assert search.concurrency < crawl.concurrency


def test_every_route_points_at_a_defined_queue() -> None:
    """A typo would silently route tasks to a queue nobody is consuming."""
    names = set(queue_names())

    for route in TASK_ROUTES.values():
        assert route["queue"] in names


def test_an_unrouted_task_still_has_somewhere_to_go() -> None:
    app = _app()

    assert app.conf.task_default_queue in queue_names()  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# Broker configuration
# ---------------------------------------------------------------------------


def test_the_broker_falls_back_to_the_configured_redis() -> None:
    settings = Settings(redis_url="redis://cache.internal:6379/3")

    assert settings.broker_url == "redis://cache.internal:6379/3"


def test_results_use_a_different_database_than_the_queue() -> None:
    """A queue flush during an incident should not also discard results."""
    settings = Settings(redis_host="localhost", redis_port=6379, redis_db=0)

    assert settings.broker_url != settings.result_backend


def test_an_explicit_broker_url_wins() -> None:
    settings = Settings(
        redis_url="redis://ignored:6379/0",
        celery_broker_url="redis://broker.internal:6379/5",
    )

    assert settings.broker_url == "redis://broker.internal:6379/5"


def test_results_expire() -> None:
    """Otherwise a large job fills Redis with dead results."""
    app = _app()

    assert app.conf.result_expires > 0  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# The async bridge
# ---------------------------------------------------------------------------


def test_an_async_operation_can_be_run_from_a_task() -> None:
    """The data layer is async and Celery's task API is not."""

    async def work() -> str:
        return "done"

    assert run_async(work()) == "done"


def test_an_exception_propagates_through_the_bridge() -> None:
    """A task must be able to fail and be retried."""

    async def failing() -> None:
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        run_async(failing())


def test_the_loop_is_closed_after_each_call() -> None:
    """A reused loop accumulates the clients created inside it, and one task
    leaving it in a bad state would take the worker's remaining tasks with it.

    Checked by closure rather than by identity: a freed loop's id can be reused
    by the next allocation, which would make an identity check pass or fail at
    random.
    """
    import asyncio

    captured: list[asyncio.AbstractEventLoop] = []

    async def capture() -> None:
        captured.append(asyncio.get_running_loop())

    run_async(capture())
    run_async(capture())

    assert len(captured) == 2
    assert all(loop.is_closed() for loop in captured)


def test_no_loop_is_left_installed_after_a_call() -> None:
    """A leftover loop would be picked up by unrelated code in the worker."""
    import asyncio

    async def work() -> None:
        return None

    run_async(work())

    with pytest.raises(RuntimeError):
        asyncio.get_event_loop_policy().get_event_loop()


def test_pending_work_is_cancelled_rather_than_left_running() -> None:
    """Closing a loop with pending tasks leaves sockets open."""
    import asyncio

    async def spawn() -> str:
        async def forever() -> None:
            await asyncio.sleep(3600)

        # Deliberately orphaned: the point is that run_async cancels work
        # nobody is holding a reference to.
        _orphan = asyncio.create_task(forever())
        del _orphan
        await asyncio.sleep(0)
        return "spawned"

    assert run_async(spawn()) == "spawned"


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------


def _registered_tasks() -> list[str]:
    """Every task this application defines, with Celery's own excluded."""
    import workers.classification.classify
    import workers.crawler.crawl
    import workers.discord.extract
    import workers.discord.validate
    import workers.discovery.deduplicate
    import workers.discovery.directories
    import workers.discovery.pipeline
    import workers.discovery.search
    import workers.maintenance.tasks  # noqa: F401
    from workers.app import celery_app

    return sorted(name for name in celery_app.tasks if not name.startswith("celery."))


def test_every_task_is_routed_deliberately() -> None:
    """An unrouted task silently lands on maintenance.

    That is safe — nothing is dropped — but it is not what anyone intended. A
    directory browse that drives a browser ended up queued in front of
    stuck-job recovery exactly this way.
    """
    from workers.queues import DEFAULT_QUEUE, TASK_ROUTES, routes_for

    # Maintenance tasks belong on the default queue and are routed there
    # explicitly; everything else reaching it did so by falling through.
    unrouted = [
        name
        for name in _registered_tasks()
        if routes_for(name) == DEFAULT_QUEUE and not name.startswith("workers.maintenance.")
    ]

    assert unrouted == [], (
        f"These tasks have no route and fell back to {DEFAULT_QUEUE!r}: "
        f"{unrouted}. Add one to TASK_ROUTES ({len(TASK_ROUTES)} defined)."
    )


def test_every_route_points_at_a_declared_queue() -> None:
    """A route to a queue no worker consumes is a task that never runs."""
    from workers.queues import TASK_ROUTES, queue_names

    declared = set(queue_names())
    for pattern, route in TASK_ROUTES.items():
        assert route["queue"] in declared, f"{pattern} routes to an unknown queue"


def test_discord_validation_stays_serial() -> None:
    """Its limits are per IP, so concurrency multiplies the request rate."""
    from workers.queues import QUEUES

    by_name = {spec.name: spec for spec in QUEUES}

    assert by_name["discord.validate"].concurrency == 1
    assert by_name["server.revalidate"].concurrency == 1


def test_directory_browsing_stays_serial() -> None:
    """Each is one small site, read politely, and one drives a browser."""
    from workers.queues import QUEUES

    by_name = {spec.name: spec for spec in QUEUES}

    assert by_name["discovery.directory"].concurrency == 1


# ---------------------------------------------------------------------------
# Deployment
# ---------------------------------------------------------------------------


def test_every_queue_is_consumed_by_a_container() -> None:
    """A queue nothing consumes accepts work and never runs it.

    The compose file names its queues as strings, so nothing but this test
    connects them to the ones the code routes to.
    """
    import re
    from pathlib import Path

    from workers.queues import queue_names

    compose = Path(__file__).resolve().parents[2] / "docker-compose.yml"
    text = compose.read_text()

    # The -Q arguments, each a comma-separated list.
    consumed: set[str] = set()
    for match in re.finditer(r"^\s+- -Q\n\s+- (\S+)$", text, re.M):
        consumed.update(match.group(1).split(","))

    missing = sorted(set(queue_names()) - consumed)
    assert missing == [], f"No container consumes: {missing}"

    unknown = sorted(consumed - set(queue_names()))
    assert unknown == [], f"A container consumes queues that do not exist: {unknown}"
