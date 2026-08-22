"""Migration integrity.

These guard the two ways a migration set silently rots: drifting away from the
models, and having a downgrade that does not actually reverse the upgrade.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from backend.models import Base

REPO_ROOT = Path(__file__).resolve().parents[2]

# These tests drop and recreate the whole schema, so they must not share a
# database with the model tests — otherwise whichever runs second finds no
# tables. They get their own, and Alembic's comparison API is synchronous, so
# the URL uses psycopg rather than asyncpg.
SYNC_TEST_URL = os.environ.get(
    "MIGRATION_TEST_DATABASE_URL",
    "postgresql+psycopg://discovery:devpassword@localhost:55432/"
    "discord_discovery_migrations",
)


def _skip_alembic_bookkeeping(
    obj: object, name: str | None, type_: str, reflected: bool, compare_to: object
) -> bool:
    """Exclude Alembic's own version table from the comparison."""
    del obj, reflected, compare_to
    return not (type_ == "table" and name == "alembic_version")


def _alembic_config(url: str) -> Config:
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


@pytest.fixture
def migrated_database() -> object:
    """A database with every migration applied, torn down afterwards."""
    try:
        engine = create_engine(SYNC_TEST_URL)
        with engine.connect() as connection:
            connection.execute(text("DROP SCHEMA public CASCADE"))
            connection.execute(text("CREATE SCHEMA public"))
            connection.commit()
    except Exception as exc:  # pragma: no cover - environment, not a test failure
        pytest.skip(f"Test database unavailable: {type(exc).__name__}: {exc}")

    from alembic import command

    config = _alembic_config(SYNC_TEST_URL)
    command.upgrade(config, "head")
    yield engine

    command.downgrade(config, "base")
    engine.dispose()


def test_there_is_exactly_one_head() -> None:
    """Two heads mean a merge was skipped and upgrades become ambiguous."""
    script = ScriptDirectory.from_config(_alembic_config(SYNC_TEST_URL))

    assert len(script.get_heads()) == 1


def test_every_migration_has_a_downgrade() -> None:
    """A migration without a real downgrade cannot be rolled back in an incident."""
    script = ScriptDirectory.from_config(_alembic_config(SYNC_TEST_URL))

    for revision in script.walk_revisions():
        source = Path(revision.path).read_text(encoding="utf-8")
        body = source.split("def downgrade()", 1)[1]
        assert "op." in body, (
            f"Migration {revision.revision} has an empty downgrade; it cannot be reversed."
        )


def test_migrations_produce_the_schema_the_models_describe(
    migrated_database: object,
) -> None:
    """Autogenerate must find nothing to do against a migrated database.

    Any difference here means a model changed without a migration, and the
    schema in production will not match the code that queries it.
    """
    with migrated_database.connect() as connection:  # type: ignore[attr-defined]
        context = MigrationContext.configure(
            connection,
            opts={
                "compare_type": True,
                "compare_server_default": True,
                "include_object": _skip_alembic_bookkeeping,
            },
        )
        diff = compare_metadata(context, Base.metadata)

    assert diff == [], f"Models and migrations have drifted: {diff}"


def test_downgrade_removes_every_application_table(migrated_database: object) -> None:
    """A downgrade must leave nothing behind but Alembic's own bookkeeping."""
    from alembic import command

    config = _alembic_config(SYNC_TEST_URL)
    command.downgrade(config, "base")

    inspector = inspect(migrated_database)  # type: ignore[arg-type]
    remaining = set(inspector.get_table_names()) - {"alembic_version"}

    assert remaining == set()

    command.upgrade(config, "head")  # restore for the fixture's teardown
