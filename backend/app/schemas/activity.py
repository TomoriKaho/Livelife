from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field, JsonValue

from app.schemas.information import Information, MapPlace


class ActivityDetail(BaseModel):
    information: Information
    group_id: UUID | None
    attendance: str
    registration_text: str | None
    sources: list[dict[str, JsonValue]]
    changes: list[dict[str, JsonValue]] = Field(default_factory=list)


class ActivityPage(BaseModel):
    items: list[ActivityDetail]
    next_offset: int | None


class CalendarInformation(BaseModel):
    id: UUID
    title: str | None
    platform: str
    source_name: str | None
    activity_date: date | None
    activity_end_date: date | None
    activity_all_day: bool
    activity_start_at: datetime | None
    activity_end_at: datetime | None
    activity_status: str
    activity_location: str | None
    place: MapPlace | None


class CalendarSummary(BaseModel):
    information: CalendarInformation
    attendance: str


class CalendarSummaryPage(BaseModel):
    items: list[CalendarSummary]
    next_offset: int | None
