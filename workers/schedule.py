"""The Celery Beat schedule (use case UC-54).

Cadences are chosen against what each sweep costs rather than by habit:

* **Revalidation** runs hourly but processes a bounded batch. That spreads the
  request load evenly instead of producing one large burst a day, which matters
  because the limiting factor is Discord's tolerance rather than our throughput.
* **Classification of unscored communities** runs often, because it recovers
  work lost to a provider outage and costs nothing when there is none.
* **Pruning and stuck-job recovery** run daily. They are cheap but touch a lot
  of rows, and neither is urgent.

Every entry has an explicit queue. Without one a scheduled task lands on the
default queue, which may have no worker consuming it — a schedule that silently
does nothing is worse than one that fails.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from backend.core.config import Settings, get_settings


def build_schedule(settings: Settings | None = None) -> dict[str, dict[str, Any]]:
    """Assemble the beat schedule from configuration."""
    settings = settings or get_settings()

    return {
        # --- Invite health ---
        "revalidate-due-invites": {
            "task": "workers.discord.revalidate.due",
            "schedule": timedelta(minutes=settings.schedule_revalidate_invites_minutes),
            "options": {"queue": "server.revalidate", "expires": 3600},
        },
        "retry-unknown-invites": {
            "task": "workers.maintenance.retry_unknown_invites",
            "schedule": timedelta(minutes=settings.schedule_retry_failed_minutes),
            "options": {"queue": "maintenance", "expires": 1800},
        },
        # --- Backlog recovery ---
        "classify-unscored": {
            "task": "workers.classification.classify_unscored",
            "schedule": timedelta(minutes=settings.schedule_retry_failed_minutes),
            "options": {"queue": "server.classify", "expires": 1800},
        },
        "deduplicate-sweep": {
            "task": "workers.discovery.deduplicate.sweep",
            "schedule": timedelta(hours=6),
            "options": {"queue": "server.deduplicate", "expires": 3600},
        },
        "finalise-discovery-jobs": {
            "task": "workers.discovery.finalise_jobs",
            "schedule": timedelta(minutes=2),
            "options": {"queue": "maintenance", "expires": 300},
        },
        # --- Housekeeping ---
        "recover-stuck-jobs": {
            "task": "workers.maintenance.recover_stuck_jobs",
            "schedule": timedelta(minutes=30),
            "options": {"queue": "maintenance", "expires": 1800},
        },
        "pipeline-health": {
            "task": "workers.maintenance.pipeline_health",
            "schedule": timedelta(minutes=15),
            "options": {"queue": "maintenance", "expires": 900},
        },
        "prune-old-logs": {
            "task": "workers.maintenance.prune_old_logs",
            "schedule": timedelta(minutes=settings.schedule_maintenance_minutes),
            "options": {"queue": "maintenance", "expires": 3600},
        },
        "prune-unprocessed-results": {
            "task": "workers.maintenance.prune_unprocessed_results",
            "schedule": timedelta(minutes=settings.schedule_maintenance_minutes),
            "options": {"queue": "maintenance", "expires": 3600},
        },
    }
