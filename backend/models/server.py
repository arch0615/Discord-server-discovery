"""Discovered communities, their invites, sources, and human review.

The canonical-server pattern is central here: one ``DiscordServer`` row per real
community, with every place it was found preserved as a separate
``ServerSource`` row (use case UC-20). Rediscovering a known community adds a
source and updates ``last_seen_at`` rather than creating a duplicate
(use case UC-64).
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.core.enums import InviteStatus, JoinStatus, ReviewStatus, SourceType
from backend.models.base import Base, TimestampMixin, enum_column

if TYPE_CHECKING:
    from backend.models.classification import ClassificationResult
    from backend.models.occupation import Occupation


class DiscordServer(Base, TimestampMixin):
    """A canonical community record."""

    __tablename__ = "discord_servers"
    __table_args__ = (
        # Guild ID is the authoritative identity, but it is only known once an
        # invite resolves — so it is nullable, and unique only among rows that
        # have one.
        UniqueConstraint("guild_id", name="uq_discord_servers_guild_id"),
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
        CheckConstraint(
            "relevance_score >= 0 AND relevance_score <= 100",
            name="relevance_score_range",
        ),
        # Counts are unknown-or-non-negative; null means "not publicly
        # available" and must never be coerced to zero (use case UC-31).
        CheckConstraint(
            "member_count IS NULL OR member_count >= 0", name="member_count_non_negative"
        ),
        CheckConstraint(
            "online_count IS NULL OR online_count >= 0", name="online_count_non_negative"
        ),
        # Composite indexes matching the server table's common filter
        # combinations. relevance_score carries its own index for the default
        # ordering.
        Index("ix_discord_servers_country_language", "country", "language"),
        Index(
            "ix_discord_servers_review_relevance",
            "review_status",
            "relevance_score",
        ),
        Index(
            "ix_discord_servers_discovered_relevance",
            "first_discovered_at",
            "relevance_score",
        ),
        # The default list ordering, restricted to rows a read can return.
        # NULLS LAST is explicit because DESC implies NULLS FIRST, and an
        # index whose null ordering differs from the query's cannot serve the
        # sort — measured at 54ms without it and 1.1ms with it, over 200k rows.
        Index(
            "ix_discord_servers_live_relevance",
            text("relevance_score DESC NULLS LAST"),
            text("id DESC"),
            postgresql_where=text("merged_into_id IS NULL"),
        ),
        # The activity chart's window.
        Index(
            "ix_discord_servers_live_discovered",
            "first_discovered_at",
            postgresql_where=text("merged_into_id IS NULL"),
        ),
        # Trigram indexes for the search box, which is a leading-wildcard
        # ILIKE that no btree index can serve. 68ms to 0.4ms over 200k rows.
        Index(
            "ix_discord_servers_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
        Index(
            "ix_discord_servers_description_trgm",
            "description",
            postgresql_using="gin",
            postgresql_ops={"description": "gin_trgm_ops"},
        ),
        Index(
            "ix_discord_servers_industry_trgm",
            "industry",
            postgresql_using="gin",
            postgresql_ops={"industry": "gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    guild_id: Mapped[str | None] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    icon_url: Mapped[str | None] = mapped_column(String(500))

    member_count: Mapped[int | None] = mapped_column(Integer)
    online_count: Mapped[int | None] = mapped_column(Integer)

    language: Mapped[str | None] = mapped_column(String(40), index=True)
    language_confidence: Mapped[float | None] = mapped_column(Float)
    country: Mapped[str | None] = mapped_column(String(80), index=True)
    country_confidence: Mapped[float | None] = mapped_column(Float)
    industry: Mapped[str | None] = mapped_column(String(120))

    # --- Relevance: three stored inputs, one derived score ---
    keyword_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    ai_relevance_score: Mapped[float | None] = mapped_column(Float)
    ai_confidence: Mapped[float | None] = mapped_column(Float)
    relevance_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, index=True
    )

    review_status: Mapped[ReviewStatus] = mapped_column(
        enum_column(ReviewStatus), nullable=False, default=ReviewStatus.UNREVIEWED
    )

    # The operator's own progress, set from the table. Indexed because it is
    # the column an operator working through a list sorts and filters on —
    # "what have I not looked at yet" is the whole point of having it.
    join_status: Mapped[JoinStatus] = mapped_column(
        enum_column(JoinStatus),
        nullable=False,
        default=JoinStatus.NONE,
        server_default=JoinStatus.NONE.value,
        index=True,
    )

    first_discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Set when this record was merged into another. The row is kept rather than
    # deleted so a merge is reversible and its discovery history survives —
    # merging is destructive and the wrong merge must be undoable.
    merged_into_id: Mapped[int | None] = mapped_column(
        ForeignKey("discord_servers.id", ondelete="SET NULL"), index=True
    )

    invites: Mapped[list[DiscordInvite]] = relationship(
        back_populates="server", cascade="all, delete-orphan", lazy="selectin"
    )
    sources: Mapped[list[ServerSource]] = relationship(
        back_populates="server", cascade="all, delete-orphan", lazy="selectin"
    )
    occupation_links: Mapped[list[ServerOccupation]] = relationship(
        back_populates="server", cascade="all, delete-orphan", lazy="selectin"
    )
    classifications: Mapped[list[ClassificationResult]] = relationship(
        back_populates="server", cascade="all, delete-orphan"
    )
    reviews: Mapped[list[ServerReview]] = relationship(
        back_populates="server", cascade="all, delete-orphan"
    )


class DiscordInvite(Base, TimestampMixin):
    """One public invite pointing at a community.

    A community can have several invites in different states; it remains
    reachable while at least one is valid (use case UC-63).
    """

    __tablename__ = "discord_invites"
    __table_args__ = (
        UniqueConstraint("invite_code", name="uq_discord_invites_invite_code"),
        Index("ix_discord_invites_status_checked", "status", "last_checked_at"),
        # Serves the server list's "filter by invite status" semi-join
        # entirely inside the index.
        Index("ix_discord_invites_status_server", "status", "server_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    server_id: Mapped[int | None] = mapped_column(
        ForeignKey("discord_servers.id", ondelete="CASCADE"), index=True
    )

    invite_code: Mapped[str] = mapped_column(String(64), nullable=False)
    invite_url: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[InviteStatus] = mapped_column(
        enum_column(InviteStatus), nullable=False, default=InviteStatus.UNKNOWN
    )

    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Retry bookkeeping, so a transient failure is retried and a permanent one
    # is not retried forever.
    check_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(300))
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)

    server: Mapped[DiscordServer | None] = relationship(back_populates="invites")


class ServerSource(Base, TimestampMixin):
    """Where a community was discovered.

    Every discovery is kept, even when the same community is found repeatedly,
    because this table is what makes source effectiveness measurable
    (use cases UC-20, UC-47).
    """

    __tablename__ = "server_sources"
    __table_args__ = (
        UniqueConstraint("server_id", "source_url", name="uq_server_sources_server_url"),
        Index("ix_server_sources_type_discovered", "source_type", "discovered_at"),
        # As above, for "filter by source".
        Index("ix_server_sources_type_server", "source_type", "server_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    server_id: Mapped[int] = mapped_column(
        ForeignKey("discord_servers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    query_id: Mapped[int | None] = mapped_column(
        ForeignKey("search_queries.id", ondelete="SET NULL"), index=True
    )

    source_type: Mapped[SourceType] = mapped_column(enum_column(SourceType), nullable=False)
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    source_title: Mapped[str | None] = mapped_column(String(500))
    source_snippet: Mapped[str | None] = mapped_column(Text)

    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    server: Mapped[DiscordServer] = relationship(back_populates="sources")


class ServerOccupation(Base):
    """Links a community to an occupation it is relevant to.

    ``assigned_by`` records provenance — keyword matching, the classifier, or a
    human — because a human correction must be distinguishable from a model
    guess when auditing why a server carries a label (use case UC-79).
    """

    __tablename__ = "server_occupations"
    __table_args__ = (
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        CheckConstraint("assigned_by IN ('keyword', 'ai', 'human')", name="assigned_by_valid"),
    )

    server_id: Mapped[int] = mapped_column(
        ForeignKey("discord_servers.id", ondelete="CASCADE"), primary_key=True
    )
    occupation_id: Mapped[int] = mapped_column(
        ForeignKey("occupations.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    assigned_by: Mapped[str] = mapped_column(String(16), nullable=False, default="ai")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    server: Mapped[DiscordServer] = relationship(back_populates="occupation_links")
    occupation: Mapped[Occupation] = relationship(back_populates="server_links")


class ServerReview(Base):
    """A human verdict on a community.

    Reviews are append-only history rather than a mutable field, so a change of
    mind is auditable and an earlier judgement is never silently overwritten
    (use case UC-80). The current verdict is mirrored onto
    ``DiscordServer.review_status`` for filtering.
    """

    __tablename__ = "server_reviews"
    __table_args__ = (Index("ix_server_reviews_server_created", "server_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    server_id: Mapped[int] = mapped_column(
        ForeignKey("discord_servers.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    status: Mapped[ReviewStatus] = mapped_column(enum_column(ReviewStatus), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    server: Mapped[DiscordServer] = relationship(back_populates="reviews")


class BlockedServer(Base, TimestampMixin):
    """A community excluded from future discovery results (use case UC-39).

    Keyed by guild ID and invite code rather than by row id, so a block survives
    the community being rediscovered through a different source or invite.
    """

    __tablename__ = "blocked_servers"
    __table_args__ = (
        UniqueConstraint("guild_id", name="uq_blocked_servers_guild_id"),
        UniqueConstraint("invite_code", name="uq_blocked_servers_invite_code"),
        CheckConstraint(
            "guild_id IS NOT NULL OR invite_code IS NOT NULL",
            name="identity_present",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    guild_id: Mapped[str | None] = mapped_column(String(32))
    invite_code: Mapped[str | None] = mapped_column(String(64))
    name: Mapped[str | None] = mapped_column(String(200))
    reason: Mapped[str | None] = mapped_column(Text)
    blocked_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class DuplicateCandidate(Base, TimestampMixin):
    """A pair of records that might be the same community.

    Guild ID and invite code are exact identifiers, so matches on them are
    merged automatically. Name and metadata similarity is not an identifier: a
    great many communities are called "Job Hub" or "Warehouse", and merging on
    resemblance destroys real records. Those pairs are recorded here for a human
    to decide (deduplication priority 4, docs/CONVENTIONS.md section 8).
    """

    __tablename__ = "duplicate_candidates"
    __table_args__ = (
        UniqueConstraint("server_id", "candidate_id", name="uq_duplicate_candidates_pair"),
        CheckConstraint("server_id <> candidate_id", name="not_self_referential"),
        CheckConstraint("similarity >= 0 AND similarity <= 1", name="similarity_range"),
        CheckConstraint("status IN ('pending', 'merged', 'rejected')", name="status_valid"),
        Index("ix_duplicate_candidates_status_similarity", "status", "similarity"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    server_id: Mapped[int] = mapped_column(
        ForeignKey("discord_servers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    candidate_id: Mapped[int] = mapped_column(
        ForeignKey("discord_servers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    similarity: Mapped[float] = mapped_column(Float, nullable=False)
    #: Human-readable explanation of why these looked alike.
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    #: pending until an operator decides.
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    reviewed_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
