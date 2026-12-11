import uuid
from datetime import datetime, timedelta, timezone

from app.models import LectureSession, SessionStatus
from tests.conftest import create_session, create_student, default_catalog, enroll, iso


def make_course(client, code="CS101", name="Computer Science"):
    response = client.post("/courses", json={"code": code, "name": name})
    assert response.status_code == 201, response.text
    return response.json()


def make_room(client, name="Room 204", **extra):
    response = client.post("/classrooms", json={"name": name, **extra})
    assert response.status_code == 201, response.text
    return response.json()


# ---- courses -------------------------------------------------------------------------

def test_course_code_is_trimmed_and_uppercased(client):
    course = make_course(client, code="  cs101 ")
    assert course["code"] == "CS101" and course["is_active"] is True


def test_duplicate_course_code_is_rejected(client):
    make_course(client)
    response = client.post("/courses", json={"code": "cs101", "name": "Again"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "COURSE_CODE_EXISTS"


def test_list_courses_by_code_and_update(client):
    make_course(client, "CS101")
    math = make_course(client, "MA101", "Calculus")
    assert [c["code"] for c in client.get("/courses").json()] == ["CS101", "MA101"]
    assert [c["id"] for c in client.get("/courses?code=ma101").json()] == [math["id"]]
    updated = client.patch(f"/courses/{math['id']}", json={"name": "Calculus I", "is_active": False}).json()
    assert updated["name"] == "Calculus I" and updated["is_active"] is False
    assert [c["code"] for c in client.get("/courses?active_only=true").json()] == ["CS101"]
    assert client.get("/courses/999").status_code == 404


# ---- classrooms ----------------------------------------------------------------------

def test_classroom_create_duplicate_and_update(client):
    room = make_room(client, "Room 204", building="B", capacity=60)
    assert (room["building"], room["capacity"]) == ("B", 60)
    dup = client.post("/classrooms", json={"name": "Room 204"})
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "CLASSROOM_NAME_EXISTS"
    other = make_room(client, "Lab 1")
    clash = client.patch(f"/classrooms/{other['id']}", json={"name": "Room 204"})
    assert clash.status_code == 409
    assert client.patch(f"/classrooms/{other['id']}", json={"capacity": 30}).json()["capacity"] == 30


def test_classroom_capacity_must_be_positive(client):
    assert client.post("/classrooms", json={"name": "X", "capacity": 0}).status_code == 422


# ---- enrollments ---------------------------------------------------------------------

def test_enroll_by_codes_reports_each_case(client):
    course = make_course(client)
    create_student(client, "S1", enroll_default=False)
    create_student(client, "S2", enroll_default=False)
    first = enroll(client, course["id"], "S1", "S2", "S1", "NOPE")
    assert first == {"added": ["S1", "S2"], "already_enrolled": [], "not_found": ["NOPE"]}
    second = enroll(client, course["id"], "S2")
    assert second == {"added": [], "already_enrolled": ["S2"], "not_found": []}
    codes = [s["student_code"] for s in client.get(f"/courses/{course['id']}/students").json()]
    assert codes == ["S1", "S2"]


def test_unenroll(client):
    course = make_course(client)
    s1 = create_student(client, "S1", enroll_default=False)
    enroll(client, course["id"], "S1")
    assert client.delete(f"/courses/{course['id']}/students/{s1['id']}").status_code == 204
    assert client.get(f"/courses/{course['id']}/students").json() == []
    again = client.delete(f"/courses/{course['id']}/students/{s1['id']}")
    assert again.status_code == 404 and again.json()["error"]["code"] == "NOT_ENROLLED"


def test_enroll_needs_at_least_one_code(client):
    course = make_course(client)
    assert client.post(f"/courses/{course['id']}/students", json={"student_codes": []}).status_code == 422


# ---- sessions ------------------------------------------------------------------------

def test_session_title_defaults_to_course_and_includes_names(client):
    course, room = make_course(client), make_room(client)
    session = create_session(client, open_it=False, course_id=course["id"], classroom_id=room["id"])
    assert session["title"] == "CS101 - Computer Science"
    assert session["course"] == {"id": course["id"], "code": "CS101", "name": "Computer Science"}
    assert session["classroom"] == {"id": room["id"], "name": "Room 204"}


def test_session_needs_existing_active_course_and_room(client):
    course, room = default_catalog(client)
    now = datetime.now(timezone.utc)
    body = {"scheduled_start": iso(now), "scheduled_end": iso(now + timedelta(hours=1))}

    missing = client.post("/sessions", json={**body, "classroom_id": room["id"]})
    assert missing.status_code == 422  # course_id is required
    unknown = client.post("/sessions", json={**body, "course_id": 999, "classroom_id": room["id"]})
    assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "COURSE_NOT_FOUND"
    no_room = client.post("/sessions", json={**body, "course_id": course["id"], "classroom_id": 999})
    assert no_room.json()["error"]["code"] == "CLASSROOM_NOT_FOUND"

    client.patch(f"/courses/{course['id']}", json={"is_active": False})
    inactive = client.post("/sessions", json={**body, "course_id": course["id"], "classroom_id": room["id"]})
    assert inactive.status_code == 409 and inactive.json()["error"]["code"] == "COURSE_INACTIVE"


def test_list_sessions_filters(client):
    cs, ma = make_course(client, "CS101"), make_course(client, "MA101")
    room = make_room(client)
    a = create_session(client, course_id=cs["id"], classroom_id=room["id"])
    b = create_session(client, open_it=False, course_id=ma["id"], classroom_id=room["id"])
    assert [s["id"] for s in client.get(f"/sessions?course_id={cs['id']}").json()] == [a["id"]]
    assert [s["id"] for s in client.get("/sessions?status=scheduled").json()] == [b["id"]]
    assert len(client.get(f"/sessions?classroom_id={room['id']}").json()) == 2


# ---- attendance and summary with enrollment ------------------------------------------

def test_student_not_enrolled_in_course_is_rejected(client):
    other = make_course(client, "MA101", "Calculus")
    student = create_student(client, "S1")  # enrolled in the default course only
    session = create_session(client, course_id=other["id"])
    response = client.post("/attendance", json={
        "student_id": student["id"], "session_id": session["id"], "method": "rfid",
        "event_id": str(uuid.uuid4())})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "NOT_ENROLLED"


def test_summary_counts_only_enrolled_students(client):
    session = create_session(client)
    present = create_student(client, "S1")
    create_student(client, "S2")  # enrolled, absent
    create_student(client, "S3", enroll_default=False)  # not in this course: not absent
    client.post("/attendance", json={"student_id": present["id"], "session_id": session["id"], "method": "rfid",
        "event_id": str(uuid.uuid4())})
    summary = client.get(f"/sessions/{session['id']}/summary").json()
    assert summary["counts"] == {"present": 1, "late": 0, "absent": 1}
    assert [s["student_code"] for s in summary["absent"]] == ["S2"]


def test_old_session_without_course_accepts_any_active_student(client, db):
    student = create_student(client, "S1", enroll_default=False)
    create_student(client, "S2", enroll_default=False)
    now = datetime.now(timezone.utc)
    old = LectureSession(title="Before courses", scheduled_start=now - timedelta(minutes=5),
                         scheduled_end=now + timedelta(hours=1), status=SessionStatus.OPEN,
                         opened_at=now - timedelta(minutes=5))
    db.add(old)
    db.commit()
    response = client.post("/attendance", json={"student_id": student["id"], "session_id": old.id, "method": "rfid",
        "event_id": str(uuid.uuid4())})
    assert response.status_code == 201
    summary = client.get(f"/sessions/{old.id}/summary").json()
    assert summary["counts"] == {"present": 1, "late": 0, "absent": 1}
    assert client.get(f"/sessions/{old.id}").json()["course"] is None
