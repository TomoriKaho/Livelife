"""Source articles, canonical activities and evidence-bearing source associations."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base
from app.db.types import UTCDateTime


class SourceArticle(Base):
    __tablename__ = "source_articles"
    __table_args__ = (UniqueConstraint("platform", "source_id", name="uq_source_article"),)
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    platform: Mapped[str] = mapped_column(String(64))
    source_id: Mapped[str] = mapped_column(String(255))
    information_id: Mapped[UUID] = mapped_column(
        ForeignKey("information_items.id", ondelete="RESTRICT"), unique=True
    )
    revision: Mapped[int] = mapped_column()
    job_id: Mapped[UUID] = mapped_column(Uuid)
    fingerprint: Mapped[str] = mapped_column(String(64))
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime())


class ActivityRecord(Base):
    __tablename__ = "activities"
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    group_id: Mapped[UUID] = mapped_column(Uuid)
    # Canonical facts contain selected evidence only, never a copy of the full article.
    facts: Mapped[dict] = mapped_column(JSON)
    available: Mapped[bool] = mapped_column()
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime())


class ActivitySource(Base):
    __tablename__ = "activity_sources"
    __table_args__ = (Index("ix_activity_source_article", "article_id"),)
    activity_id: Mapped[UUID] = mapped_column(ForeignKey("activities.id"), primary_key=True)
    article_id: Mapped[UUID] = mapped_column(ForeignKey("source_articles.id"), primary_key=True)
    active: Mapped[bool] = mapped_column()
    evidence: Mapped[dict] = mapped_column(JSON)
    job_id: Mapped[UUID] = mapped_column(Uuid)


class ActivityChange(Base):
    __tablename__ = "activity_changes"
    __table_args__ = (
        UniqueConstraint("activity_id", "revision", name="uq_activity_change_revision"),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    activity_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    revision: Mapped[int] = mapped_column()
    before: Mapped[dict] = mapped_column(JSON)
    after: Mapped[dict] = mapped_column(JSON)
    evidence: Mapped[dict] = mapped_column(JSON)
    announced_at: Mapped[datetime] = mapped_column(UTCDateTime())
    processed_at: Mapped[datetime] = mapped_column(UTCDateTime())
    job_id: Mapped[UUID] = mapped_column(Uuid)
    actor: Mapped[str] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(String(1000))
