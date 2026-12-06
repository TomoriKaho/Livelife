"""Content-addressed originals and explicit source/permission observations."""

from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base
from app.db.types import UTCDateTime


class PosterAsset(Base):
    __tablename__ = "poster_assets"
    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    size: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    format: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    deletion_reason: Mapped[str | None] = mapped_column(String(1000))


class PosterSource(Base):
    __tablename__ = "poster_sources"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    asset_sha256: Mapped[str] = mapped_column(ForeignKey("poster_assets.sha256"), index=True)
    image_url: Mapped[str | None] = mapped_column(String(4096), index=True)
    source: Mapped[dict] = mapped_column(JSON)
    authorization: Mapped[str] = mapped_column(String(1000))
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
