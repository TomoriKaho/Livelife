from uuid import UUID

from pydantic import BaseModel, JsonValue

from app.schemas.information import Information


class ActivityDetail(BaseModel):
    information: Information
    group_id: UUID | None
    attendance: str
    registration_text: str | None
    sources: list[dict[str, JsonValue]]


class ActivityPage(BaseModel):
    items: list[ActivityDetail]
    next_offset: int | None
