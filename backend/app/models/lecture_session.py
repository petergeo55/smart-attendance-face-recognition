import enum
from datetime import datetime

from sqlalchemy import Enum, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.timeutils import utcnow
from app.database.base import Base
from app.models.classroom import Classroom
from app.models.course import Course
from app.models.types import UTCDateTime


class SessionStatus(str, enum.Enum):
    SCHEDULED = "scheduled"
    OPEN = "open"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class LectureSession(Base):
    """A lecture of one course in one classroom, during which attendance can be recorded.

    course_id / classroom_id are nullable only for sessions created before courses existed
    (migration 0002). The API requires both for every new session. Doctors come with
    login and roles (Milestone 5).
    """

    __tablename__ = "lecture_sessions"
    # At most ONE open lecture per classroom (the camera of a room records for that one).
    __table_args__ = (
        Index(
            "uq_one_open_session_per_classroom", "classroom_id", unique=True,
            postgresql_where=text("status = 'open'"), sqlite_where=text("status = 'open'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id"), nullable=True, index=True)
    classroom_id: Mapped[int | None] = mapped_column(
        ForeignKey("classrooms.id"), nullable=True, index=True
    )
    scheduled_start: Mapped[datetime] = mapped_column(UTCDateTime())
    scheduled_end: Mapped[datetime] = mapped_column(UTCDateTime())
    status: Mapped[SessionStatus] = mapped_column(
        Enum(
            SessionStatus,
            native_enum=False,
            length=20,
            values_callable=lambda e: [m.value for m in e],
        ),
        default=SessionStatus.SCHEDULED,
    )
    opened_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # Per-session override of the global LATE_AFTER_MINUTES setting.
    late_after_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utcnow, onupdate=utcnow
    )

    course: Mapped[Course | None] = relationship()
    classroom: Mapped[Classroom | None] = relationship()
