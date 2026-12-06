from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from app.schemas.information import Platform, ShortText
from app.schemas.profile import INTEREST_CATALOG


class ContentQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    keyword: ShortText | None = None
    platform: Platform | None = None
    source_name: ShortText | None = None
    tag: str | None = None
    limit: int = Field(default=20, ge=1, le=50)
    offset: int = Field(default=0, ge=0)

    @field_validator("tag")
    @classmethod
    def fixed_tag(cls, value):
        if value is not None and value not in INTEREST_CATALOG:
            raise ValueError("Use a fixed interest ID")
        return value


class ContentTag(BaseModel):
    tag: str
    label: str
    quote: str


class ContentProcessing(BaseModel):
    state: Literal[
        "unprocessed", "pending", "processing", "ready", "unmatched", "failed", "ambiguous", "stale"
    ]
    content_hash: str
    version: str
    job_id: UUID | None = None
    processed_at: datetime | None = None
    summary_quote: str | None = None
    tags: list[ContentTag] = Field(default_factory=list)
    error: str | None = None


class ContentArticle(BaseModel):
    id: UUID
    title: str | None
    excerpt: str
    platform: str
    source_name: str | None
    source_url: HttpUrl | None
    published_at: datetime | None
    fetched_at: datetime
    source_id: str = ""
    processing: ContentProcessing | None = None


class ContentPage(BaseModel):
    items: list[ContentArticle]
    next_offset: int | None
