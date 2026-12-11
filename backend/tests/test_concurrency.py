"""Concurrent duplicate scans must produce exactly one attendance row.

NOTE: this runs on SQLite (the development database). Re-run the suite against
PostgreSQL before relying on this guarantee in production (see README).
"""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.models import AttendanceMethod, AttendanceRecord, LectureSession, SessionStatus, Student
from app.services.attendance import register_attendance

WORKERS = 10


def test_concurrent_duplicate_scans_create_one_row(db, session_factory):
    now = datetime.now(timezone.utc)
    student = Student(student_code="STU001", full_name="Student One")
    session = LectureSession(
        title="Concurrent lecture",
        scheduled_start=now - timedelta(minutes=5),
        scheduled_end=now + timedelta(hours=2),
        status=SessionStatus.OPEN,
        opened_at=now - timedelta(minutes=5),
    )
    db.add_all([student, session])
    db.commit()
    student_id, session_id = student.id, session.id

    barrier = threading.Barrier(WORKERS)

    def worker() -> bool:
        worker_db = session_factory()
        try:
            barrier.wait()  # release all threads at the same moment
            outcome = register_attendance(
                worker_db,
                student_id=student_id,
                session_id=session_id,
                method=AttendanceMethod.RFID,
                event_id=uuid.uuid4(),  # each call is a different event
            )
            return outcome.created
        finally:
            worker_db.close()

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = [f.result() for f in [pool.submit(worker) for _ in range(WORKERS)]]

    assert results.count(True) == 1
    assert results.count(False) == WORKERS - 1
    row_count = db.scalar(select(func.count()).select_from(AttendanceRecord))
    assert row_count == 1
