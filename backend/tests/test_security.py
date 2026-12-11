"""Who may do what (Phase 3): every non-public route needs a login, roles are enforced, a
device is locked to its own classroom, logout and lockout work."""

from datetime import datetime, timedelta, timezone

import pytest

from app.main import app
from tests.conftest import TEST_PASSWORD, create_session, create_student, default_catalog, iso, login_as, use_device

PUBLIC = {("GET", "/health"), ("GET", "/dashboard"), ("GET", "/"), ("POST", "/auth/login")}


DOCS = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}  # API documentation pages


def all_routes():
    """Every API operation, taken from the OpenAPI schema (all routers included)."""
    for path, operations in app.openapi()["paths"].items():
        if path not in DOCS:
            for method in operations:
                yield method.upper(), path


def fill(path: str) -> str:
    for name in ("session_id", "student_id", "course_id", "classroom_id", "user_id", "device_id"):
        path = path.replace("{" + name + "}", "1")
    return path


def test_every_route_except_public_ones_needs_a_login(client):
    client.headers.pop("Authorization")
    checked = 0
    for method, path in all_routes():
        if (method, path) in PUBLIC:
            continue
        response = client.request(method, fill(path), json={})
        assert response.status_code == 401, (method, path, response.status_code)
        checked += 1
    assert checked >= 25


def test_a_garbage_or_logged_out_token_is_refused(client):
    assert client.get("/auth/me").json()["role"] == "admin"
    assert client.post("/auth/logout").status_code == 204
    assert client.get("/auth/me").status_code == 401  # the same token, after logout
    client.headers["Authorization"] = "Bearer usr_not-a-real-token"
    assert client.get("/students").status_code == 401


def test_doctor_can_read_and_run_lectures_but_not_manage(client, session_factory):
    course, room = default_catalog(client)  # made by the admin
    login_as(client, session_factory, "doctor")
    assert client.get("/students").status_code == 200
    assert client.post("/students", json={"student_code": "X1", "full_name": "x"}).status_code == 403
    assert client.post("/courses", json={"code": "ZZ1", "name": "z"}).status_code == 403
    assert client.post(f"/courses/{course['id']}/students", json={"student_codes": ["X1"]}).status_code == 403
    assert client.get("/users").status_code == 403
    assert client.post("/devices", json={"name": "c", "classroom_id": room["id"]}).status_code == 403
    session = create_session(client)  # doctors start and open lectures
    assert client.post(f"/sessions/{session['id']}/close").status_code == 200


def test_device_is_locked_to_its_classroom(client, session_factory):
    student = create_student(client, "S1")
    mine = create_session(client)
    other_room = client.post("/classrooms", json={"name": "Other Room"}).json()
    theirs = create_session(client, classroom_id=other_room["id"])
    use_device(client, session_factory, mine["classroom_id"])

    body = {"student_id": student["id"], "session_id": mine["id"], "method": "rfid",
            "event_id": "11111111-1111-1111-1111-111111111111", "device_id": "forged-name"}
    ok = client.post("/attendance", json=body)
    assert ok.status_code == 201
    assert ok.json()["record"]["device_id"] == "cam-test"  # from the key, not from the body

    body.update(session_id=theirs["id"], event_id="22222222-2222-2222-2222-222222222222")
    assert client.post("/attendance", json=body).status_code == 403
    assert [s["id"] for s in client.get("/sessions").json()] == [mine["id"]]
    assert client.get(f"/sessions/{theirs['id']}").status_code == 403
    assert client.get(f"/sessions/{theirs['id']}/roster").status_code == 403
    assert client.get(f"/sessions/{mine['id']}/roster").status_code == 200
    assert client.get(f"/attendance?session_id={mine['id']}").status_code == 200
    assert client.get("/attendance").status_code == 403  # must name a lecture of its room


def test_device_cannot_create_open_or_read_names(client, session_factory):
    course, room = default_catalog(client)
    session = create_session(client, open_it=False)
    use_device(client, session_factory, room["id"])
    now = datetime.now(timezone.utc)
    create = client.post("/sessions", json={"course_id": course["id"], "classroom_id": room["id"],
                                            "scheduled_start": iso(now), "scheduled_end": iso(now + timedelta(hours=1))})
    assert create.status_code == 403
    assert client.post(f"/sessions/{session['id']}/open").status_code == 403
    assert client.get(f"/sessions/{session['id']}/summary").status_code == 403
    assert client.get("/students").status_code == 403
    assert client.get("/devices").status_code == 403
    assert client.post("/devices/heartbeat").json()["classroom_id"] == room["id"]


def test_revoked_device_key_stops_working(client):
    _, room = default_catalog(client)
    made = client.post("/devices", json={"name": "cam-a", "classroom_id": room["id"]}).json()
    admin_auth = client.headers["Authorization"]
    client.headers["Authorization"] = f"Bearer {made['key']}"
    assert client.post("/devices/heartbeat").status_code == 200
    client.headers["Authorization"] = admin_auth
    assert client.post(f"/devices/{made['device']['id']}/revoke").json()["is_active"] is False
    client.headers["Authorization"] = f"Bearer {made['key']}"
    assert client.post("/devices/heartbeat").status_code == 401


def test_replaced_device_key_invalidates_the_old_one(client):
    _, room = default_catalog(client)
    made = client.post("/devices", json={"name": "cam-b", "classroom_id": room["id"]}).json()
    fresh = client.post(f"/devices/{made['device']['id']}/key").json()["key"]
    assert fresh != made["key"]
    client.headers["Authorization"] = f"Bearer {made['key']}"
    assert client.post("/devices/heartbeat").status_code == 401
    client.headers["Authorization"] = f"Bearer {fresh}"
    assert client.post("/devices/heartbeat").status_code == 200


def test_only_one_open_lecture_per_classroom(client):
    first = create_session(client)
    second = create_session(client, open_it=False)
    busy = client.post(f"/sessions/{second['id']}/open")
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "ROOM_BUSY"
    other_room = client.post("/classrooms", json={"name": "Room B"}).json()
    elsewhere = create_session(client, classroom_id=other_room["id"])  # another room: fine
    assert elsewhere["status"] == "open"
    client.post(f"/sessions/{first['id']}/close")
    assert client.post(f"/sessions/{second['id']}/open").status_code == 200


def test_wrong_passwords_lock_the_account(client, session_factory):
    login_as(client, session_factory, "doctor", "dr-lock")
    for _ in range(5):
        assert client.post("/auth/login", json={"username": "dr-lock", "password": "wrong-pass"}).status_code == 401
    locked = client.post("/auth/login", json={"username": "dr-lock", "password": TEST_PASSWORD})
    assert locked.status_code == 429 and locked.json()["error"]["code"] == "ACCOUNT_LOCKED"


def test_unknown_user_and_wrong_password_look_the_same(client):
    a = client.post("/auth/login", json={"username": "nobody-here", "password": "whatever-1"})
    b = client.post("/auth/login", json={"username": "test-admin", "password": "whatever-1"})
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_password_change_logs_the_user_out(client, session_factory):
    admin_auth = client.headers["Authorization"]
    login_as(client, session_factory, "doctor", "dr-x")
    doctor_auth = client.headers["Authorization"]
    doctor_id = client.get("/auth/me").json()["user_id"]
    client.headers["Authorization"] = admin_auth
    assert client.patch(f"/users/{doctor_id}", json={"password": "a-new-password"}).status_code == 200
    client.headers["Authorization"] = doctor_auth
    assert client.get("/auth/me").status_code == 401


def test_admin_cannot_disable_themselves(client):
    me = client.get("/auth/me").json()
    assert client.patch(f"/users/{me['user_id']}", json={"is_active": False}).status_code == 409


@pytest.mark.parametrize("bad", ["ab", "has space", "plus+sign"])
def test_username_rules(client, bad):
    response = client.post("/users", json={"username": bad, "full_name": "x", "role": "doctor",
                                           "password": "long-enough-1"})
    assert response.status_code == 422
