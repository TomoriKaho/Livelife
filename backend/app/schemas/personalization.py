from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class Recommendation(BaseModel):
    id: UUID
    kind: Literal["activity", "article"]
    title: str | None
    excerpt: str
    source_url: str | None
    platform: str
    source_name: str | None
    activity_status: str
    activity_revision: int
    activity_date: date | None
    activity_start_at: datetime | None
    activity_location: str | None
    reasons: list[str]
    classification_job_id: UUID | None
    evidence: list[dict[str, str]]
    classification: Literal["agent", "general"]


class RecommendationPage(BaseModel):
    items: list[Recommendation]
    next_offset: int | None
    mode: Literal["general", "personalized"]
    degraded: bool
    notice: str


class Reminder(BaseModel):
    id: int = Field(gt=0, le=2147483647)
    activity_id: UUID
    title: str
    body: str
    at: datetime
    start_at: datetime
    revision: int


class ReminderPlan(BaseModel):
    owner: UUID
    items: list[Reminder]
    limited: bool
    as_of: datetime
    remote_push_available: Literal[False]


class Notice(BaseModel):
    id: int
    activity_id: UUID
    kind: Literal["reminder", "change", "recommendation"]
    title: str
    body: str
    created_at: datetime
    read: bool
    target_kind: Literal["article", "activity"]
    source_url: str | None


class Inbox(BaseModel):
    items: list[Notice]
    unread: int
    next_offset: int | None
