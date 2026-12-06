from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, HttpUrl

from app.schemas.content_feed import ContentProcessing


class ArticleFavoriteItem(BaseModel):
    id: UUID
    saved_at: datetime
    available: bool
    title: str | None
    platform: str
    source_name: str | None
    source_url: HttpUrl | None
    published_at: datetime | None
    excerpt: str = ""
    processing: ContentProcessing | None = None


class ArticleFavoritePage(BaseModel):
    items: list[ArticleFavoriteItem]
    total: int
    next_offset: int | None
