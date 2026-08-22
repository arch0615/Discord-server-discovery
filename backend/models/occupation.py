"""Occupations and the keywords that drive query generation."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.core.enums import KeywordType
from backend.models.base import Base, TimestampMixin, enum_column

if TYPE_CHECKING:
    from backend.models.server import ServerOccupation


class Occupation(Base, TimestampMixin):
    """A workforce occupation targeted by discovery (use case UC-03)."""

    __tablename__ = "occupations"
    __table_args__ = (
        UniqueConstraint("name", name="uq_occupations_name"),
        Index("ix_occupations_active_category", "active", "category"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text)

    # Deactivating excludes an occupation from new automated discovery while
    # preserving its servers, searches, keywords, and metrics (use case UC-05).
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)

    keywords: Mapped[list[Keyword]] = relationship(
        back_populates="occupation", cascade="all, delete-orphan", lazy="selectin"
    )
    server_links: Mapped[list[ServerOccupation]] = relationship(
        back_populates="occupation", cascade="all, delete-orphan"
    )


class Keyword(Base, TimestampMixin):
    """A search term belonging to an occupation (use case UC-06).

    Stored normalised — whitespace collapsed, lowercased — which is what makes
    the uniqueness constraint meaningful.
    """

    __tablename__ = "keywords"
    __table_args__ = (
        UniqueConstraint(
            "occupation_id", "keyword", "keyword_type", name="uq_keywords_occupation"
        ),
        CheckConstraint("priority >= 1 AND priority <= 10", name="priority_range"),
        Index("ix_keywords_occupation_active", "occupation_id", "active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    occupation_id: Mapped[int] = mapped_column(
        ForeignKey("occupations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    keyword: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    keyword_type: Mapped[KeywordType] = mapped_column(
        enum_column(KeywordType), nullable=False, default=KeywordType.PRIMARY
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    occupation: Mapped[Occupation] = relationship(back_populates="keywords")
