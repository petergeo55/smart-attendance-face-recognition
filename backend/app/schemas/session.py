from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.core.config import get_settings
from app.models.lecture_session import SessionStatus
from app.schemas.catalog import ClassroomBrief, CourseBrief
from app.schemas.common import DbId, UtcDatetime

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class SessionCreate(BaseModel):
    course_id: DbId
    classroom_id: DbId
    # Optional: defaults to "<course code> - <course name>".
    title: Title | None = None
    # Timezone is required, e.g. "2026-11-12T10:00:00+02:00" (Cairo) or "...Z" (UTC).
    scheduled_start: UtcDatetime
    scheduled_end: UtcDatetime
    late_after_minutes: int | None = Field(default=None, ge=0, le=600)

    @model_validator(mode="after")
    def check_range(self) -> "SessionCreate":
        if self.scheduled_end <= self.scheduled_start:
            raise ValueError("scheduled_end must be after scheduled_start")
        hours = get_settings().max_session_hours
        if (self.scheduled_end - self.scheduled_start).total_seconds() > hours * 3600:
            raise ValueError(f"a lecture may last at most {hours} hours")
        return self


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    course_id: int | None  # None only for sessions created before courses existed
    classroom_id: int | None
    course: CourseBrief | None
    classroom: ClassroomBrief | None
    scheduled_start: datetime
    scheduled_end: datetime
    status: SessionStatus
    opened_at: datetime | None
    closed_at: datetime | None
    late_after_minutes: int | None
    created_at: datetime
