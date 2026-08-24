"""Crawler and source activity log (specification section 42)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.core.enums import SourceType
from backend.models.base import Base, enum_column


class CrawlerLog(Base):
    """One outbound request to an external source.

    This is the record that makes source degradation visible: a rising error
    rate against one source shows up here before it shows up as missing results
    (use case UC-48).
    """

    __tablename__ = "crawler_logs"
    __table_args__ = (
        Index("ix_crawler_logs_source_created", "source_type", "created_at"),
        Index("ix_crawler_logs_status_created", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("discovery_jobs.id", ondelete="SET NULL"), index=True
    )

    source_type: Mapped[SourceType] = mapped_column(enum_column(SourceType), nullable=False)
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    # Wide enough for every FetchOutcome value. "robots_unavailable" is 18
    # characters, so a narrower column silently fails exactly when a site
    # refuses us — the case most worth logging.
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    response_code: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[float | None] = mapped_column(Float)
    error: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
