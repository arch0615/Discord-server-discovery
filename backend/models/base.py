"""Declarative base, shared column types, and mixins."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, MetaData, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Deterministic constraint names. Without these, Alembic autogenerate emits
# migrations that drop and recreate constraints under database-assigned names,
# and a downgrade cannot find what to reverse.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Base class for every model."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    def __repr__(self) -> str:
        identifier = getattr(self, "id", None)
        return f"<{type(self).__name__} id={identifier}>"


def enum_column(python_enum: type, **kwargs: Any) -> SAEnum:
    """Store an enum as a checked VARCHAR rather than a native PostgreSQL type.

    Native enum types require an ALTER TYPE to add a value, which cannot run
    inside a transaction on older PostgreSQL and makes routine additions —
    another invite state, another source — needlessly awkward. A VARCHAR with a
    CHECK constraint gives the same validation and a trivial migration.
    """
    return SAEnum(
        python_enum,
        native_enum=False,
        values_callable=lambda enum_cls: [member.value for member in enum_cls],
        length=32,
        **kwargs,
    )


class TimestampMixin:
    """Server-side creation and update timestamps.

    Defaults are set by the database, so a row written by a worker, a migration,
    or psql all get consistent values.
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


def utc_now_column(**kwargs: Any) -> Mapped[datetime]:
    """A timezone-aware timestamp column defaulting to now()."""
    return mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, **kwargs
    )
