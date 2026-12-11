"""Attendance engine: all business rules for recording attendance (Spec Section 10)."""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import exists, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.timeutils import ensure_utc, utcnow
from app.models import (
    AttendanceMethod,
    AttendanceRecord,
    AttendanceStatus,
    Enrollment,
    LectureSession,
    SessionStatus,
    Student,
)
from app.services.catalog import is_enrolled
from app.services.rules import classify_status
from app.services.sessions import get_session_or_404

logger = logging.getLogger("attendance")


@dataclass
class AttendanceOutcome:
    record: AttendanceRecord
    created: bool


def _assert_session_accepts(session: LectureSession, occurred_at: datetime) -> None:
    """The event time must fall inside the window in which the session was open.

    Judging by occurred_at (not by 'now') means an offline event replayed after the
    lecture ended is still accepted, while a late scan on a closed session is not.
    """
    if session.status not in (SessionStatus.OPEN, SessionStatus.CLOSED) or session.opened_at is None:
        raise AppError("SESSION_NOT_OPEN", "Session is not open for attendance.", 409)
    if occurred_at < session.opened_at:
        raise AppError("SESSION_NOT_OPEN", "Event happened before the session was opened.", 409)
    if session.closed_at is not None and occurred_at > session.closed_at:
        raise AppError("SESSION_CLOSED", "Session is closed.", 409)


def _find_by_student_session(db: Session, student_id: int, session_id: int) -> AttendanceRecord | None:
    return db.scalar(
        select(AttendanceRecord).where(
            AttendanceRecord.student_id == student_id,
            AttendanceRecord.session_id == session_id,
        )
    )


def register_attendance(
    db: Session,
    *,
    student_id: int,
    session_id: int,
    method: AttendanceMethod,
    occurred_at: datetime | None = None,
    event_id: uuid.UUID | str | None = None,
    device_id: str | None = None,
    verification_score: float | None = None,
    liveness_passed: bool | None = None,
    now: datetime | None = None,
) -> AttendanceOutcome:
    settings = get_settings()
    now = now or utcnow()
    occurred_at = ensure_utc(occurred_at) if occurred_at is not None else now
    if event_id is None:
        # Devices must send their own id, otherwise a retry would create a second event.
        if method in (AttendanceMethod.FACE, AttendanceMethod.RFID):
            raise AppError("EVENT_ID_REQUIRED", "event_id is required for face and rfid.", 422)
        event_id = uuid.uuid4()
    event_id = str(event_id)

    # 1. Idempotent replay: the same event_id returns the original record, even if the
    #    session has been closed since (this is what offline retries rely on).
    existing = db.scalar(select(AttendanceRecord).where(AttendanceRecord.event_id == event_id))
    if existing is not None:
        if existing.student_id == student_id and existing.session_id == session_id:
            return AttendanceOutcome(existing, created=False)
        raise AppError("EVENT_ID_CONFLICT", "event_id was already used for a different event.", 409)

    if method == AttendanceMethod.MANUAL:
        raise AppError(
            "METHOD_NOT_SUPPORTED",
            "Manual attendance needs the authorized-correction workflow (Milestone 5).",
            422,
        )
    if occurred_at > now + timedelta(minutes=settings.future_tolerance_minutes):
        raise AppError("INVALID_TIMESTAMP", "occurred_at is in the future.", 422)

    # 2. Identify the student.
    student = db.get(Student, student_id)
    if student is None:
        raise AppError("STUDENT_NOT_FOUND", f"Student {student_id} not found.", 404)
    if not student.is_active:
        raise AppError("STUDENT_INACTIVE", "Student is deactivated.", 409)

    # 3. Validate the lecture session.
    session = db.get(LectureSession, session_id)
    if session is None:
        raise AppError("SESSION_NOT_FOUND", f"Session {session_id} not found.", 404)
    _assert_session_accepts(session, occurred_at)

    # 4. The student must be enrolled in the session's course (sessions created before
    #    courses existed have no course: any active student is accepted there).
    if session.course_id is not None and not is_enrolled(db, student_id, session.course_id):
        raise AppError("NOT_ENROLLED", "Student is not enrolled in this session's course.", 422)

    # 5. Face attendance requires a passed liveness check (real thresholds: Milestone 2/3).
    if method == AttendanceMethod.FACE and liveness_passed is not True:
        raise AppError("LIVENESS_REQUIRED", "Face attendance requires liveness_passed=true.", 422)

    # 6. Duplicate prevention: one record per (student, session), whatever the event_id.
    duplicate = _find_by_student_session(db, student_id, session_id)
    if duplicate is not None:
        return AttendanceOutcome(duplicate, created=False)

    # 7. Create the record.
    late_after = (
        session.late_after_minutes
        if session.late_after_minutes is not None
        else settings.late_after_minutes
    )
    record = AttendanceRecord(
        event_id=event_id,
        student_id=student_id,
        session_id=session_id,
        occurred_at=occurred_at,
        recorded_at=now,
        status=classify_status(occurred_at, session.scheduled_start, late_after),
        method=method,
        device_id=device_id,
        verification_score=verification_score,
        liveness_passed=liveness_passed,
    )
    db.add(record)
    try:
        db.commit()
    except IntegrityError:
        # Two requests raced: the database unique constraints are the final guard.
        db.rollback()
        duplicate = _find_by_student_session(db, student_id, session_id)
        if duplicate is not None:
            return AttendanceOutcome(duplicate, created=False)
        by_event = db.scalar(select(AttendanceRecord).where(AttendanceRecord.event_id == event_id))
        if by_event is not None:
            raise AppError("EVENT_ID_CONFLICT", "event_id was already used for a different event.", 409)
        raise
    db.refresh(record)
    logger.info(
        "attendance created student=%s session=%s method=%s status=%s event=%s",
        student_id, session_id, method.value, record.status.value, event_id,
    )
    return AttendanceOutcome(record, created=True)


def _expected(session: LectureSession, *columns):
    """SELECT columns FROM the students expected in this lecture: the course's enrolled
    active students (or every active student for an old session without a course)."""
    query = select(*columns).select_from(Student).where(Student.is_active.is_(True))
    if session.course_id is not None:
        query = query.join(Enrollment, Enrollment.student_id == Student.id).where(
            Enrollment.course_id == session.course_id
        )
    return query


def _has_no_record(session_id: int):
    # NOT EXISTS (correlated on students.id) uses the (student_id, session_id) unique index.
    return ~exists().where(
        AttendanceRecord.student_id == Student.id, AttendanceRecord.session_id == session_id
    )


def session_summary(db: Session, session_id: int) -> dict:
    session = get_session_or_404(db, session_id)

    rows = db.execute(
        select(AttendanceRecord, Student)
        .join(Student, Student.id == AttendanceRecord.student_id)
        .where(AttendanceRecord.session_id == session_id)
        .order_by(AttendanceRecord.occurred_at)
    ).all()
    attendees = [
        {
            "student_id": student.id,
            "student_code": student.student_code,
            "full_name": student.full_name,
            "status": record.status,
            "method": record.method,
            "occurred_at": record.occurred_at,
        }
        for record, student in rows
    ]
    present = [a for a in attendees if a["status"] == AttendanceStatus.PRESENT]
    late = [a for a in attendees if a["status"] == AttendanceStatus.LATE]

    absent = list(
        db.scalars(
            _expected(session, Student).where(_has_no_record(session_id)).order_by(Student.student_code)
        )
    )
    return {
        "session_id": session_id,
        "counts": {"present": len(present), "late": len(late), "absent": len(absent)},
        "present": present,
        "late": late,
        "absent": absent,
    }


def session_counts(db: Session, session_id: int) -> dict:
    """The board's numbers with COUNT queries only (no per-student rows)."""
    session = get_session_or_404(db, session_id)
    by_status = dict(
        db.execute(
            select(AttendanceRecord.status, func.count())
            .where(AttendanceRecord.session_id == session_id)
            .group_by(AttendanceRecord.status)
        ).all()
    )
    present = by_status.get(AttendanceStatus.PRESENT, 0)
    late = by_status.get(AttendanceStatus.LATE, 0)
    # Same definition as the summary (see SessionCounts): expected students with no record.
    # Not expected - present - late, which goes negative once an attendee is unenrolled.
    absent = db.scalar(_expected(session, func.count(Student.id)).where(_has_no_record(session_id)))
    last = db.execute(
        select(Student.student_code, Student.full_name, AttendanceRecord.status, AttendanceRecord.occurred_at)
        .join(Student, Student.id == AttendanceRecord.student_id)
        .where(AttendanceRecord.session_id == session_id)
        .order_by(AttendanceRecord.occurred_at.desc(), AttendanceRecord.id.desc())
        .limit(1)
    ).first()
    return {
        "session_id": session_id,
        "status": session.status,
        "present": present,
        "late": late,
        "absent": absent,
        "total": present + late + absent,
        "last": last._asdict() if last is not None else None,
    }


def session_roster(db: Session, session_id: int) -> list[dict]:
    """[{id, student_code}] of the students expected in this lecture, by student_code."""
    session = get_session_or_404(db, session_id)
    rows = db.execute(_expected(session, Student.id, Student.student_code).order_by(Student.student_code))
    return [row._asdict() for row in rows]
