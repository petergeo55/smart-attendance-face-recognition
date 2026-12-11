from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.attendance import AttendanceMethod, AttendanceStatus
from app.models.lecture_session import SessionStatus
from app.schemas.common import DbId, UtcDatetime
from app.schemas.student import StudentOut


class AttendanceCreate(BaseModel):
    student_id: DbId
    session_id: DbId
    method: AttendanceMethod
    # Optional. Defaults to "now". Offline devices send the real capture time.
    occurred_at: UtcDatetime | None = None
    # Required for face/rfid (EVENT_ID_REQUIRED): it is what makes retries idempotent.
    event_id: UUID | None = None
    device_id: str | None = Field(default=None, max_length=64)
    # Cosine similarity: -1..1, never NaN/inf.
    verification_score: float | None = Field(default=None, ge=-1, le=1, allow_inf_nan=False)
    liveness_passed: bool | None = None


class AttendanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: str
    student_id: int
    session_id: int
    occurred_at: datetime
    recorded_at: datetime
    status: AttendanceStatus
    method: AttendanceMethod
    device_id: str | None
    verification_score: float | None
    liveness_passed: bool | None


class AttendanceResult(BaseModel):
    result: Literal["created", "already_recorded"]
    record: AttendanceOut


class AttendeeOut(BaseModel):
    student_id: int
    student_code: str
    full_name: str
    status: AttendanceStatus
    method: AttendanceMethod
    occurred_at: datetime


class SessionSummary(BaseModel):
    session_id: int
    counts: dict[str, int]
    present: list[AttendeeOut]
    late: list[AttendeeOut]
    # Derived: expected students (enrolled + active) with no record.
    absent: list[StudentOut]


class LastScan(BaseModel):
    student_code: str
    full_name: str
    status: AttendanceStatus
    occurred_at: datetime


class SessionCounts(BaseModel):
    """Cheap aggregate for polling boards (no per-student lists).

    Same numbers as /summary: present/late count every record of the session (also of a
    student unenrolled/deactivated later), absent = expected students with no record, and
    total = present + late + absent. So absent is never negative, and total can exceed
    len(/roster) when an attendee is no longer expected.
    """

    session_id: int
    status: SessionStatus
    present: int
    late: int
    absent: int
    total: int
    last: LastScan | None


class RosterEntry(BaseModel):
    """A student expected in a lecture (what a device needs to match faces/cards)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    student_code: str
