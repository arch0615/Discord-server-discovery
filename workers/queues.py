"""Queue definitions and routing.

Each pipeline stage gets its own queue rather than sharing one
(specification section 29). That is not organisational tidiness — the stages
have genuinely different characteristics:

* **Search** is the scarcest resource: paid, quota-limited, and slow to
  replenish. It runs at low concurrency so a burst cannot spend a day's budget.
* **Crawling** is bandwidth-bound and rate limited per domain, so it can run
  wider.
* **Discord validation** must be near-serial. Its limits are per-IP, and a
  fleet of workers each running its own concurrency is how a temporary limit
  becomes a ban.
* **Classification** is bound by an external API's own limits.
* **Deduplication and maintenance** are database work and cheap.

Sharing one queue would let a backlog of crawl tasks starve validation, or a
flood of classification tasks delay the search that feeds everything.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class QueueSpec:
    """One queue and how it should be run."""

    name: str
    #: Suggested worker concurrency. Enforced by the deployment, not the code.
    concurrency: int
    description: str


QUEUES: tuple[QueueSpec, ...] = (
    QueueSpec(
        "discovery.search",
        concurrency=2,
        description="Search provider queries. Paid and quota-limited.",
    ),
    QueueSpec(
        "discovery.crawl",
        concurrency=4,
        description="Fetching public pages. Rate limited per domain.",
    ),
    QueueSpec(
        "discord.extract",
        concurrency=4,
        description="Extracting invites from fetched pages. Local work.",
    ),
    QueueSpec(
        "discord.validate",
        concurrency=1,
        description=(
            "Resolving Discord invites. Near-serial: Discord's limits are "
            "per-IP, so concurrency here multiplies the request rate."
        ),
    ),
    QueueSpec(
        "server.classify",
        concurrency=2,
        description="AI classification. Bound by the provider's own limits.",
    ),
    QueueSpec(
        "server.deduplicate",
        concurrency=2,
        description="Merging duplicate records. Database work.",
    ),
    QueueSpec(
        "server.revalidate",
        concurrency=1,
        description="Scheduled invite revalidation. Shares Discord's budget.",
    ),
    QueueSpec(
        "maintenance",
        concurrency=1,
        description="Housekeeping, statistics, and stuck-job recovery.",
    ),
)

#: Task name prefix to queue. A task whose name matches no route runs on the
#: default queue rather than being silently dropped.
TASK_ROUTES: dict[str, dict[str, str]] = {
    "workers.discovery.search.*": {"queue": "discovery.search"},
    "workers.crawler.*": {"queue": "discovery.crawl"},
    "workers.discord.extract.*": {"queue": "discord.extract"},
    "workers.discord.validate.*": {"queue": "discord.validate"},
    "workers.discord.revalidate.*": {"queue": "server.revalidate"},
    "workers.classification.*": {"queue": "server.classify"},
    "workers.discovery.deduplicate.*": {"queue": "server.deduplicate"},
    "workers.maintenance.*": {"queue": "maintenance"},
}


def queue_names() -> tuple[str, ...]:
    return tuple(spec.name for spec in QUEUES)
