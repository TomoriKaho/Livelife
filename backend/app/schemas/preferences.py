from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Identity = Literal["unspecified", "undergraduate", "postgraduate", "staff", "alumni", "visitor"]


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    identity: Identity = "unspecified"
    personalized: bool = True
    direction: Literal["interest", "explore"] = "interest"
    use_identity: bool = True
    use_interests: bool = True
    reminders: bool = False
    recommendations: bool = False
    advance_minutes: Literal[15, 30, 60] = 30
    quiet: bool = False
    onboarding_completed: bool = False


class PreferencesPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    identity: Identity | None = None
    personalized: bool | None = None
    direction: Literal["interest", "explore"] | None = None
    use_identity: bool | None = None
    use_interests: bool | None = None
    reminders: bool | None = None
    recommendations: bool | None = None
    advance_minutes: Literal[15, 30, 60] | None = None
    quiet: bool | None = None
    onboarding_completed: bool | None = None
    interests: list[str] | None = Field(default=None, max_length=10)
