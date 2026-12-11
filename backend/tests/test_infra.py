"""Contract: query count of GET /sessions, the PostgreSQL pool, and migration 0003."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect

from app.core.config import get_settings
from app.database.session import make_engine
from app.models import Classroom, Course, LectureSession

BACKEND = Path(__file__).resolve().parents[1]


# ---- selectinload --------------------------------------------------------------------

def test_list_sessions_uses_at_most_three_queries(client, db, engine):
    # 10 courses x 5 rooms so lazy loading would hit the database for most rows.
    courses = [Course(code=f"C{i}", name=f"Course {i}") for i in range(10)]
    rooms = [Classroom(name=f"Room {i}") for i in range(5)]
    db.add_all(courses + rooms)
    db.flush()
    start = datetime(2026, 11, 12, 8, 0, tzinfo=timezone.utc)
    db.add_all(
        LectureSession(title=f"L{i}", course_id=courses[i % 10].id, classroom_id=rooms[i % 5].id,
                       scheduled_start=start + timedelta(hours=i),
                       scheduled_end=start + timedelta(hours=i, minutes=90))
        for i in range(50)
    )
    db.commit()

    statements = []

    def count(_conn, _cursor, statement, *_args):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    try:
        response = client.get("/sessions?limit=50")
    finally:
        event.remove(engine, "before_cursor_execute", count)

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 50 and all(s["course"] and s["classroom"] for s in body)
    work = [s for s in statements if "auth_tokens" not in s]  # 1 more query authenticates the caller
    assert len(work) <= 3, statements


# ---- DB pool -------------------------------------------------------------------------

def test_postgresql_engine_uses_fixed_pool():
    engine = make_engine("postgresql+psycopg://user:pass@localhost:5432/attendance")  # no connect
    try:
        assert engine.pool.size() == 20
        assert engine.pool._max_overflow == 0
        assert engine.pool._pre_ping is True
        assert engine.pool._recycle == 1800
    finally:
        engine.dispose()


def test_sqlite_engine_is_unchanged(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'x.db').as_posix()}")
    try:
        assert engine.pool._pre_ping is False and engine.pool._recycle == -1
        with engine.connect() as conn:
            assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
    finally:
        engine.dispose()


# ---- migration 0003 ------------------------------------------------------------------

@pytest.fixture()
def alembic_db(tmp_path, monkeypatch):
    """A temp SQLite DB driven by Alembic in-process (no ini file: logging stays untouched)."""
    url = f"sqlite:///{(tmp_path / 'migrate.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    config = Config()
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    yield config, url
    get_settings.cache_clear()  # next call re-reads the restored environment


def _attendance_indexes(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        return {ix["name"] for ix in inspect(engine).get_indexes("attendance_records")}
    finally:
        engine.dispose()


def test_migration_0003_drops_and_restores_student_index(alembic_db):
    config, url = alembic_db
    command.upgrade(config, "head")
    assert "ix_attendance_records_student_id" not in _attendance_indexes(url)
    command.check(config)  # models and migrations agree (raises on any difference)

    command.downgrade(config, "0002")
    assert "ix_attendance_records_student_id" in _attendance_indexes(url)

    command.upgrade(config, "head")
    assert "ix_attendance_records_student_id" not in _attendance_indexes(url)
