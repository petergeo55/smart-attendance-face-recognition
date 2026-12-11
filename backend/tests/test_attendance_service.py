"""Service-level tests where the clock is controlled (offline-replay behavior)."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core.errors import AppError
from app.models import AttendanceMethod, LectureSession, SessionStatus, Student
from app.services.attendance import register_attendance

T0 = datetime(2026, 11, 12, 8, 0, tzinfo=timezone.utc)


@pytest.fixture()
def closed_session(db):
    """A lecture that was open 08:00-09:00 and is now closed."""
    student = Student(student_code="STU001", full_name="Student One")
    session = LectureSession(
        title="Closed lecture",
        scheduled_start=T0,
        scheduled_end=T0 + timedelta(hours=2),
        status=SessionStatus.CLOSED,
        opened_at=T0,
        closed_at=T0 + timedelta(hours=1),
    )
    db.add_all([student, session])
    db.commit()
    return student, session


def test_offline_event_inside_window_is_accepted_after_close(db, closed_session):
    student, session = closed_session
    outcome = register_attendance(
        db,
        student_id=student.id,
        session_id=session.id,
        method=AttendanceMethod.RFID,
        event_id=uuid.uuid4(),
        occurred_at=T0 + timedelta(minutes=10),  # happened while the session was open
        now=T0 + timedelta(hours=5),  # synchronized much later
    )
    assert outcome.created is True
    assert outcome.record.status.value == "present"
    assert outcome.record.recorded_at == T0 + timedelta(hours=5)


def test_event_after_close_is_rejected(db, closed_session):
    student, session = closed_session
    with pytest.raises(AppError) as exc:
        register_attendance(
            db,
            student_id=student.id,
            session_id=session.id,
            method=AttendanceMethod.RFID,
            event_id=uuid.uuid4(),
            occurred_at=T0 + timedelta(hours=1, minutes=30),
            now=T0 + timedelta(hours=5),
        )
    assert exc.value.code == "SESSION_CLOSED"


def test_event_before_open_is_rejected(db, closed_session):
    student, session = closed_session
    with pytest.raises(AppError) as exc:
        register_attendance(
            db,
            student_id=student.id,
            session_id=session.id,
            method=AttendanceMethod.RFID,
            event_id=uuid.uuid4(),
            occurred_at=T0 - timedelta(minutes=5),
            now=T0 + timedelta(hours=5),
        )
    assert exc.value.code == "SESSION_NOT_OPEN"


def test_replay_after_close_returns_original_record(db, closed_session):
    student, session = closed_session
    event_id = "11111111-1111-1111-1111-111111111111"
    first = register_attendance(
        db, student_id=student.id, session_id=session.id, method=AttendanceMethod.RFID,
        occurred_at=T0 + timedelta(minutes=10), event_id=event_id, now=T0 + timedelta(hours=5),
    )
    replay = register_attendance(
        db, student_id=student.id, session_id=session.id, method=AttendanceMethod.RFID,
        occurred_at=T0 + timedelta(minutes=10), event_id=event_id, now=T0 + timedelta(hours=6),
    )
    assert first.created is True and replay.created is False
    assert replay.record.id == first.record.id


def test_late_is_judged_by_event_time_not_sync_time(db, closed_session):
    student, session = closed_session
    outcome = register_attendance(
        db, student_id=student.id, session_id=session.id, method=AttendanceMethod.RFID,
        occurred_at=T0 + timedelta(minutes=40), event_id=uuid.uuid4(), now=T0 + timedelta(hours=5),
    )
    assert outcome.record.status.value == "late"
