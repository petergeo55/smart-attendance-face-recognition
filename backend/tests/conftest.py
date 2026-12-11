from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
import app.core.security as security
from argon2 import PasswordHasher

# Cheap password hashing in tests only (production keeps argon2id's recommended cost).
security._hasher = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1)
from app.database.base import Base
from app.database.session import get_db, make_engine
from app.main import app


@pytest.fixture()
def engine(tmp_path):
    eng = make_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db(session_factory):
    session = session_factory()
    yield session
    session.close()


@pytest.fixture()
def client(session_factory):
    def override_get_db():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        # Every test client is logged in as an admin unless the test logs out / uses anon().
        login_as(test_client, session_factory, "admin")
        yield test_client
    app.dependency_overrides.clear()


TEST_PASSWORD = "test-password-123"


def login_as(client, session_factory, role: str, username: str | None = None) -> dict:
    """Create a user with this role (once) and put its token on the client."""
    from app.models import User
    from app.services.auth import create_user

    username = username or f"test-{role}"
    with session_factory() as db:
        if db.query(User).filter_by(username=username).first() is None:
            create_user(db, username, f"Test {role}", role, TEST_PASSWORD)
    response = client.post("/auth/login", json={"username": username, "password": TEST_PASSWORD})
    assert response.status_code == 200, response.text
    client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
    return response.json()


def use_device(client, session_factory, classroom_id: int, name: str = "cam-test") -> str:
    """Create a device in this classroom and switch the client to its key."""
    from app.services.auth import create_device

    with session_factory() as db:
        _, key = create_device(db, name, classroom_id)
    client.headers["Authorization"] = f"Bearer {key}"
    return key


# ---- helpers used by the API tests -------------------------------------------------

def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def default_catalog(client) -> tuple[dict, dict]:
    """The course and classroom that helper-created sessions use (created once per client)."""
    if not hasattr(client, "_catalog"):
        course = client.post("/courses", json={"code": "TST101", "name": "Test Course"})
        room = client.post("/classrooms", json={"name": "Test Room"})
        assert course.status_code == 201 and room.status_code == 201, (course.text, room.text)
        client._catalog = (course.json(), room.json())
    return client._catalog


def enroll(client, course_id: int, *codes: str) -> dict:
    response = client.post(f"/courses/{course_id}/students", json={"student_codes": list(codes)})
    assert response.status_code == 200, response.text
    return response.json()


def create_student(client, code="STU001", name="Student One", enroll_default=True) -> dict:
    """Create a student; by default also enroll them in the default test course."""
    response = client.post("/students", json={"student_code": code, "full_name": name})
    assert response.status_code == 201, response.text
    if enroll_default:
        enroll(client, default_catalog(client)[0]["id"], response.json()["student_code"])
    return response.json()


def create_session(client, *, started_minutes_ago=5, open_it=True, late_after_minutes=None,
                   course_id=None, classroom_id=None) -> dict:
    """Create a session that started N minutes ago, and optionally open it now."""
    start = datetime.now(timezone.utc) - timedelta(minutes=started_minutes_ago)
    course, room = default_catalog(client)
    payload = {
        "course_id": course_id or course["id"],
        "classroom_id": classroom_id or room["id"],
        "scheduled_start": iso(start),
        "scheduled_end": iso(start + timedelta(hours=2)),
    }
    if late_after_minutes is not None:
        payload["late_after_minutes"] = late_after_minutes
    response = client.post("/sessions", json=payload)
    assert response.status_code == 201, response.text
    session = response.json()
    if open_it:
        opened = client.post(f"/sessions/{session['id']}/open")
        assert opened.status_code == 200, opened.text
        session = opened.json()
    return session


@pytest.fixture()
def student(client):
    return create_student(client)


@pytest.fixture()
def open_session(client):
    return create_session(client)
