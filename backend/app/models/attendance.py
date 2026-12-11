import enum
from datetime import datetime

from sqlalchemy import Boolean, Enum, Float, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.lecture_session import LectureSession
from app.models.student import Student
from app.models.types import UTCDateTime


class AttendanceStatus(str, enum.Enum):
    PRESENT = "present"
    LATE = "late"
    ABSENT = "absent"


class AttendanceMethod(str, enum.Enum):
    FACE = "face"
    RFID = "rfid"
    MANUAL = "manual"  # reserved for the authorized-correction workflow (Milestone 5)


def _enum(enum_cls: type[enum.Enum]) -> Enum:
    return Enum(
        enum_cls,
        native_enum=False,
        length=20,
        values_callable=lambda e: [m.value for m in e],
    )


class AttendanceRecord(Base):
    __tablename__ = "attendance_records"
    __table_args__ = (
        UniqueConstraint("student_id", "session_id", name="uq_attendance_student_session"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Unique per event: makes retries and offline synchronization idempotent.
    event_id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    # No own index: uq_attendance_student_session (student_id first) serves student lookups.
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"))
    session_id: Mapped[int] = mapped_column(ForeignKey("lecture_sessions.id"), index=True)
    # When the student was actually seen (device time) vs when the server stored it.
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime())
    recorded_at: Mapped[datetime] = mapped_column(UTCDateTime())
    status: Mapped[AttendanceStatus] = mapped_column(_enum(AttendanceStatus))
    method: Mapped[AttendanceMethod] = mapped_column(_enum(AttendanceMethod))
    device_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verification_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    liveness_passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    student: Mapped[Student] = relationship()
    session: Mapped[LectureSession] = relationship()
