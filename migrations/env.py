"""Alembic environment.

The database URL comes from the application's settings rather than alembic.ini,
so migrations and the running service can never disagree about which database
they are pointing at.
"""

from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from backend.core.config import get_settings

# Importing the models package registers every table on Base.metadata, which is
# what autogenerate compares the live database against.
from backend.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _database_url() -> str:
    """Resolve which database to migrate.

    Precedence, most specific first:

    1. A URL already set on the config — how a caller targets one database
       explicitly, such as a test harness or a one-off run against staging.
    2. ALEMBIC_DATABASE_URL, for running migrations from a deploy step whose
       environment differs from the service's.
    3. The application settings, so an ordinary run can never migrate a
       different database than the service talks to.
    """
    explicit = config.get_main_option("sqlalchemy.url", None)
    if explicit:
        return explicit

    override = os.environ.get("ALEMBIC_DATABASE_URL")
    if override:
        return override

    return get_settings().sqlalchemy_url


config.set_main_option("sqlalchemy.url", _database_url())


def _include_object(
    obj: object, name: str | None, type_: str, reflected: bool, compare_to: object
) -> bool:
    """Keep autogenerate focused on this application's own tables."""
    del obj, reflected, compare_to
    return not (type_ == "table" and name == "alembic_version")


def run_migrations_offline() -> None:
    """Emit SQL to stdout without connecting, for review or manual application."""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        include_object=_include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        # Without these, a changed column type or default is silently missed by
        # autogenerate and the migration is incomplete.
        compare_type=True,
        compare_server_default=True,
        include_object=_include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations against an async engine."""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
