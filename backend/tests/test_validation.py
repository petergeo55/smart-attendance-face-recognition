"""Contract: input ranges are checked before they reach the database."""

import uuid

import pytest
from sqlalchemy.exc import DataError

from app.core.errors import AppError
from app.models import AttendanceMethod
from app.services import attendance as attendance_service
from app.services import catalog
from tests.conftest import create_session, create_student, default_catalog

MAX_ID = 2_147_483_647


def post_scan(client, student_id, session_id, **extra):
    payload = {"student_id": student_id, "session_id": session_id, "method": "rfid",
               "event_id": str(uuid.uuid4()), **extra}
    return client.post("/attendance", json=payload)


# ---- ids -----------------------------------------------------------------------------

@pytest.mark.parametrize("url", [
    "/students/{id}", "/courses/{id}", "/classrooms/{id}", "/sessions/{id}",
    "/sessions/{id}/summary", "/sessions/{id}/counts", "/sessions/{id}/roster",
    "/courses/{id}/students",
])
@pytest.mark.parametrize("bad", [0, -1, MAX_ID + 1])
def test_path_id_out_of_range_is_422(client, url, bad):
    assert client.get(url.format(id=bad)).status_code == 422


def test_path_id_at_the_limit_is_valid_but_missing(client):
    assert client.get(f"/sessions/{MAX_ID}").status_code == 404
    assert client.post(f"/sessions/{MAX_ID}/open").status_code == 404
    assert client.post("/sessions/0/open").status_code == 422
    assert client.delete(f"/courses/1/students/{MAX_ID + 1}").status_code == 422


@pytest.mark.parametrize("url", [
    "/attendance?session_id={v}", "/attendance?student_id={v}",
    "/sessions?course_id={v}", "/sessions?classroom_id={v}",
])
def test_query_id_out_of_range_is_422(client, url):
    assert client.get(url.format(v=0)).status_code == 422
    assert client.get(url.format(v=MAX_ID + 1)).status_code == 422
    assert client.get(url.format(v=MAX_ID)).status_code == 200


def test_body_ids_out_of_range_are_422(client):
    assert post_scan(client, 0, 1).status_code == 422
    assert post_scan(client, 1, MAX_ID + 1).status_code == 422
    course, room = default_catalog(client)
    body = {"scheduled_start": "2026-11-12T10:00:00Z", "scheduled_end": "2026-11-12T12:00:00Z"}
    assert client.post("/sessions", json={**body, "course_id": MAX_ID + 1,
                                          "classroom_id": room["id"]}).status_code == 422
    assert client.post("/sessions", json={**body, "course_id": course["id"],
                                          "classroom_id": 0}).status_code == 422


# ---- skip ----------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["/students", "/courses", "/classrooms", "/sessions", "/attendance"])
def test_skip_is_capped(client, url):
    assert client.get(f"{url}?skip=1000000").status_code == 200
    assert client.get(f"{url}?skip=1000001").status_code == 422
    assert client.get(f"{url}?skip=-1").status_code == 422


# ---- verification_score --------------------------------------------------------------

@pytest.mark.parametrize("score", [-1.01, 1.01, 5])
def test_score_outside_minus_one_to_one_is_422(client, student, open_session, score):
    response = post_scan(client, student["id"], open_session["id"], verification_score=score)
    assert response.status_code == 422


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_score_nan_or_infinite_is_422(client, student, open_session, literal):
    body = (f'{{"student_id": {student["id"]}, "session_id": {open_session["id"]}, '
            f'"method": "rfid", "event_id": "{uuid.uuid4()}", "verification_score": {literal}}}')
    response = client.post("/attendance", content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 422


def test_score_at_both_limits_is_accepted(client, open_session):
    a, b = create_student(client, "S1"), create_student(client, "S2")
    assert post_scan(client, a["id"], open_session["id"], verification_score=-1).status_code == 201
    assert post_scan(client, b["id"], open_session["id"], verification_score=1).status_code == 201


# ---- datetimes whose UTC form overflows ---------------------------------------------
# Valid AwareDatetime, but no UTC form: must be a 422 with a field location, not a 500.
EDGE_TIMES = ["9999-12-31T23:59:59-23:59", "0001-01-01T00:00:00+23:59"]


@pytest.mark.parametrize("value", EDGE_TIMES)
def test_occurred_at_that_overflows_in_utc_is_422(client, student, open_session, value):
    response = post_scan(client, student["id"], open_session["id"], occurred_at=value)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "occurred_at"]
    assert client.get("/attendance").json() == []


@pytest.mark.parametrize("field", ["scheduled_start", "scheduled_end"])
def test_session_time_that_overflows_in_utc_is_422(client, field):
    course, room = default_catalog(client)
    body = {"course_id": course["id"], "classroom_id": room["id"],
            "scheduled_start": "0001-01-02T00:00:00Z", "scheduled_end": "0001-01-03T00:00:00Z"}
    body[field] = "0001-01-01T00:00:00+23:59"
    response = client.post("/sessions", json=body)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]


def test_extreme_utc_times_are_accepted(client):
    # The same range written as UTC has a UTC form: accepted.
    # (A lecture may last at most 8 hours, so each end of the range is tried on its own.)
    course, room = default_catalog(client)
    for start, end in (("0001-01-01T00:00:00Z", "0001-01-01T02:00:00Z"),
                       ("9999-12-31T20:00:00Z", "9999-12-31T23:59:59Z")):
        response = client.post("/sessions", json={
            "course_id": course["id"], "classroom_id": room["id"],
            "scheduled_start": start, "scheduled_end": end})
        assert response.status_code == 201, response.text
    assert response.json()["scheduled_end"].startswith("9999-12-31T23:59:59")


def test_lecture_longer_than_8_hours_is_rejected(client):
    course, room = default_catalog(client)
    response = client.post("/sessions", json={
        "course_id": course["id"], "classroom_id": room["id"],
        "scheduled_start": "2026-11-15T08:00:00Z", "scheduled_end": "2026-11-15T16:00:01Z"})
    assert response.status_code == 422 and "at most 8 hours" in response.text


# ---- event_id ------------------------------------------------------------------------

@pytest.mark.parametrize("method,extra", [("rfid", {}), ("face", {"liveness_passed": True})])
def test_event_id_is_required_for_face_and_rfid(client, student, open_session, method, extra):
    payload = {"student_id": student["id"], "session_id": open_session["id"], "method": method, **extra}
    response = client.post("/attendance", json=payload)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "EVENT_ID_REQUIRED"
    assert client.get("/attendance").json() == []


def test_manual_without_event_id_still_reports_method_not_supported(client, student, open_session):
    payload = {"student_id": student["id"], "session_id": open_session["id"], "method": "manual"}
    response = client.post("/attendance", json=payload)
    assert response.json()["error"]["code"] == "METHOD_NOT_SUPPORTED"


def test_service_also_requires_event_id(db):
    with pytest.raises(AppError) as exc:
        attendance_service.register_attendance(db, student_id=1, session_id=1, method=AttendanceMethod.RFID)
    assert exc.value.code == "EVENT_ID_REQUIRED" and exc.value.status_code == 422


# ---- DataError -----------------------------------------------------------------------

def test_database_data_error_becomes_422_not_500(client, monkeypatch):
    course = default_catalog(client)[0]

    def reject(*_args, **_kwargs):
        raise DataError("SELECT secret_sql", {}, Exception("integer out of range"))

    monkeypatch.setattr(catalog, "enrolled_students", reject)
    response = client.get(f"/courses/{course['id']}/students")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_INPUT"
    assert "secret_sql" not in response.text


def test_data_error_on_write_path_becomes_422(client, student, open_session, monkeypatch):
    def reject(*_args, **_kwargs):
        raise DataError("INSERT ...", {}, Exception("value too long"))

    monkeypatch.setattr("app.api.attendance.register_attendance", reject)
    response = post_scan(client, student["id"], open_session["id"])
    assert response.status_code == 422 and response.json()["error"]["code"] == "INVALID_INPUT"
    # The app keeps working after the error.
    assert client.get(f"/sessions/{open_session['id']}/counts").status_code == 200


def test_session_create_still_works(client):
    assert create_session(client, open_it=False)["status"] == "scheduled"
