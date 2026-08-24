"""performance indexes for the server list and search

Every index here was chosen by measuring, not by guessing. Against a generated
corpus of 200,000 communities with their invites, sources and occupation links:

    the default server list      54.1 ms  ->   1.1 ms
    page 200 of that list       130.5 ms  ->  27.5 ms
    the search box               68.1 ms  ->   0.4 ms
    the activity chart          118.9 ms  ->   7.5 ms  (with the query change)
    filter by invite status         3.2 ms  (was a sequential scan)
    filter by source                4.3 ms  (was a sequential scan)

Two details that mattered more than the index choice itself:

* The list index declares NULLS LAST explicitly. `DESC` implies `NULLS FIRST`
  in PostgreSQL, and an index whose null ordering differs from the query's
  cannot serve the sort at all — the first attempt at this index was ignored
  by the planner for exactly that reason, and the list stayed at 54 ms.

* The list and activity indexes are partial, on `merged_into_id IS NULL`.
  Every read path excludes merged rows, so indexing them wastes space and
  write time on rows no query will ever return.

An index on server_occupations was measured and dropped: its primary key,
(server_id, occupation_id), already serves the occupation filter, and a second
index would have cost writes to buy nothing.

Revision ID: 7ce4e9f80189
Revises: 037009e73dd9
Create Date: 2026-08-24
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "7ce4e9f80189"
down_revision: str | None = "037009e73dd9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Trigram matching. The search box is a leading-wildcard ILIKE across three
    # columns, which no btree index can serve — this is what takes it from a
    # sequential scan to an index lookup.
    #
    # Requires privileges to create an extension. If this fails, the deploying
    # role cannot create extensions: have an administrator run
    # `CREATE EXTENSION pg_trgm;` once, and re-run the migration.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.execute(
        """
        CREATE INDEX ix_discord_servers_live_relevance
            ON discord_servers (relevance_score DESC NULLS LAST, id DESC)
            WHERE merged_into_id IS NULL
        """
    )
    op.execute(
        """
        CREATE INDEX ix_discord_servers_live_discovered
            ON discord_servers (first_discovered_at)
            WHERE merged_into_id IS NULL
        """
    )

    for column in ("name", "description", "industry"):
        op.execute(
            f"""
            CREATE INDEX ix_discord_servers_{column}_trgm
                ON discord_servers USING gin ({column} gin_trgm_ops)
            """
        )

    # Both of these serve an EXISTS filter on the server list. Leading with the
    # filtered column and carrying server_id lets the semi-join run entirely
    # inside the index.
    op.execute(
        """
        CREATE INDEX ix_discord_invites_status_server
            ON discord_invites (status, server_id)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_server_sources_type_server
            ON server_sources (source_type, server_id)
        """
    )


def downgrade() -> None:
    for index in (
        "ix_server_sources_type_server",
        "ix_discord_invites_status_server",
        "ix_discord_servers_industry_trgm",
        "ix_discord_servers_description_trgm",
        "ix_discord_servers_name_trgm",
        "ix_discord_servers_live_discovered",
        "ix_discord_servers_live_relevance",
    ):
        op.execute(f"DROP INDEX IF EXISTS {index}")

    # The extension is deliberately left in place. Dropping it would break any
    # other index or query in the database that uses trigrams, which this
    # migration knows nothing about.
