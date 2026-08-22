"""Classification history.

Every classification is appended, never overwritten. That is what lets an
operator see how a server's assessment changed over time and audit why it
carries the score it does (use case UC-80).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.models.base import Base
from backend.models.server import DiscordServer


class ClassificationResult(Base):
    """One classification pass over one community."""

    __tablename__ = "classification_results"
    __table_args__ = (
        CheckConstraint(
            "keyword_score >= 0 AND keyword_score <= 100", name="keyword_score_range"
        ),
        CheckConstraint(
            "ai_relevance_score IS NULL OR "
            "(ai_relevance_score >= 0 AND ai_relevance_score <= 100)",
            name="ai_relevance_score_range",
        ),
        CheckConstraint(
            "ai_confidence IS NULL OR (ai_confidence >= 0 AND ai_confidence <= 1)",
            name="ai_confidence_range",
        ),
        Index("ix_classification_results_server_created", "server_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    server_id: Mapped[int] = mapped_column(
        ForeignKey("discord_servers.id", ondelete="CASCADE"), nullable=False
    )

    # --- the three scoring inputs as they stood for this pass ---
    keyword_score: Mapped[float] = mapped_column(Float, nullable=False)
    ai_relevance_score: Mapped[float | None] = mapped_column(Float)
    ai_confidence: Mapped[float | None] = mapped_column(Float)
    relevance_score: Mapped[float] = mapped_column(Float, nullable=False)

    # Null when the AI stage was skipped because the keyword score fell below
    # the threshold — which is itself worth recording (use case UC-58).
    model: Mapped[str | None] = mapped_column(String(80))
    ai_skipped_reason: Mapped[str | None] = mapped_column(String(120))

    reason: Mapped[str | None] = mapped_column(Text)
    industry: Mapped[str | None] = mapped_column(String(120))
    country: Mapped[str | None] = mapped_column(String(80))
    language: Mapped[str | None] = mapped_column(String(40))

    # The classifier's full structured response, kept verbatim so a prompt or
    # parsing change can be evaluated against what the model actually returned.
    classification_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    server: Mapped[DiscordServer] = relationship(back_populates="classifications")
