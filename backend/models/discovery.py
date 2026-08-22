"""Discovery jobs, generated search queries, and raw search results."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.core.enums import JobStatus, SourceType
from backend.models.base import Base, TimestampMixin, enum_column


class DiscoveryJob(Base, TimestampMixin):
    """One discovery run and its pipeline counters (use case UC-40).

    The job stores its own configuration so a past run can be reported and
    compared without reconstructing what it was asked to do (use case UC-74).
    """

    __tablename__ = "discovery_jobs"
    __table_args__ = (Index("ix_discovery_jobs_status_created", "status", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    status: Mapped[JobStatus] = mapped_column(
        enum_column(JobStatus), nullable=False, default=JobStatus.QUEUED, index=True
    )

    # --- configuration this job ran with ---
    occupation_id: Mapped[int | None] = mapped_column(
        ForeignKey("occupations.id", ondelete="SET NULL"), index=True
    )
    country: Mapped[str | None] = mapped_column(String(80))
    language: Mapped[str | None] = mapped_column(String(40))
    sources: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    max_queries: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    min_relevance: Mapped[float] = mapped_column(Float, nullable=False, default=60.0)
    triggered_by: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # --- pipeline counters, in funnel order (use case UC-41) ---
    queries_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    queries_processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    search_results: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pages_crawled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    invites_found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unique_servers: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    relevant_servers: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicates_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    errors: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    last_error: Mapped[str | None] = mapped_column(Text)

    results: Mapped[list[SearchResult]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )


class SearchQuery(Base, TimestampMixin):
    """A generated search query and its measured performance.

    Queries are de-duplicated on their normalised text, so the same query
    produced by several keyword combinations runs once (use case UC-75). The
    performance counters let effective queries be prioritised over ones that
    return volume without relevance (use case UC-46).
    """

    __tablename__ = "search_queries"
    __table_args__ = (
        UniqueConstraint(
            "query_normalised", "source_type", name="uq_search_queries_normalised"
        ),
        CheckConstraint("priority >= 1 AND priority <= 10", name="priority_range"),
        Index("ix_search_queries_occupation_lastrun", "occupation_id", "last_run_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    occupation_id: Mapped[int | None] = mapped_column(
        ForeignKey("occupations.id", ondelete="SET NULL"), index=True
    )

    query: Mapped[str] = mapped_column(String(500), nullable=False)
    query_normalised: Mapped[str] = mapped_column(String(500), nullable=False)
    source_type: Mapped[SourceType] = mapped_column(enum_column(SourceType), nullable=False)
    country: Mapped[str | None] = mapped_column(String(80))
    language: Mapped[str | None] = mapped_column(String(40))

    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # --- performance, accumulated across runs (use case UC-46) ---
    run_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    servers_found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    relevant_servers: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class SearchResult(Base):
    """One raw result returned by a source.

    Kept so a classification can be re-run later against the context that
    produced it, without re-querying the provider (use case UC-36).
    """

    __tablename__ = "search_results"
    __table_args__ = (
        UniqueConstraint("job_id", "url", name="uq_search_results_job_url"),
        Index("ix_search_results_query_discovered", "query_id", "discovered_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("discovery_jobs.id", ondelete="CASCADE"), index=True
    )
    query_id: Mapped[int | None] = mapped_column(
        ForeignKey("search_queries.id", ondelete="SET NULL")
    )

    source_type: Mapped[SourceType] = mapped_column(enum_column(SourceType), nullable=False)
    title: Mapped[str | None] = mapped_column(String(500))
    url: Mapped[str] = mapped_column(String(1000), nullable=False, index=True)
    snippet: Mapped[str | None] = mapped_column(Text)
    rank: Mapped[int | None] = mapped_column(Integer)

    raw_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    processed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    job: Mapped[DiscoveryJob | None] = relationship(back_populates="results")
