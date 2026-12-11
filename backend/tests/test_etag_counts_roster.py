"""Contract: weak ETag/304 on polled reads, GET /sessions/{id}/counts and /roster."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core.etag import _matches
from app.models import LectureSession, SessionStatus
from tests.conftest import create_session, create_student, default_catalog, iso


def scan(client, student_id, session_id, **extra):
    payload = {"student_id": student_id, "session_id": session_id, "method": "rfid",
               "event_id": str(uuid.uuid4()), **extra}
    response = client.post("/attendance", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def backdate_open(db, session_id, minutes):
    """Pretend the session was opened N minutes ago (so earlier scans are allowed)."""
    session = db.get(LectureSession, session_id)
    session.opened_at = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    db.commit()


def old_session(db) -> LectureSession:
    """A session created before courses existed (no course, no classroom)."""
    now = datetime.now(timezone.utc)
    session = LectureSession(title="Before courses", scheduled_start=now - timedelta(minutes=5),
                             scheduled_end=now + timedelta(hours=1), status=SessionStatus.OPEN,
                             opened_at=now - timedelta(minutes=5))
    db.add(session)
    db.commit()
    return session


# ---- ETag / 304 ----------------------------------------------------------------------

ENDPOINTS = [
    "/sessions",
    "/sessions/{sid}",
    "/sessions/{sid}/summary",
    "/sessions/{sid}/counts",
    "/sessions/{sid}/roster",
    "/courses/{cid}/students",
]


@pytest.mark.parametrize("template", ENDPOINTS)
def test_etag_then_304_then_new_etag_after_change(client, template):
    session = create_session(client)
    course_id = default_catalog(client)[0]["id"]
    url = template.format(sid=session["id"], cid=course_id)
    create_student(client, "S1")

    first = client.get(url)
    assert first.status_code == 200
    etag = first.headers["etag"]
    assert etag.startswith('W/"') and etag.endswith('"')
    assert first.headers["cache-control"] == "no-cache"
    assert first.headers["content-type"].startswith("application/json")
    assert client.get(url).headers["etag"] == etag  # same data -> same tag

    cached = client.get(url, headers={"If-None-Match": etag})
    assert cached.status_code == 304
    assert cached.content == b""
    assert cached.headers["etag"] == etag
    assert cached.headers["cache-control"] == "no-cache"

    # Change what the endpoint shows: a new student (roster/absent), a scan, a closed session.
    s2 = create_student(client, "S2")
    scan(client, s2["id"], session["id"])
    client.post(f"/sessions/{session['id']}/close")
    changed = client.get(url, headers={"If-None-Match": etag})
    assert changed.status_code == 200
    assert changed.headers["etag"] != etag


def test_stale_or_garbage_if_none_match_returns_full_body(client):
    session = create_session(client)
    for value in ['W/"0000"', '"nope"', "", "garbage"]:
        response = client.get(f"/sessions/{session['id']}", headers={"If-None-Match": value})
        assert response.status_code == 200 and response.json()["id"] == session["id"]


def test_etag_body_is_the_same_json_as_before(client):
    session = create_session(client)
    body = client.get(f"/sessions/{session['id']}").json()
    assert body == session  # same fields and formats as the POST /open response


def test_if_none_match_weak_comparison_rules():
    tag = 'W/"abc"'
    assert _matches('W/"abc"', tag)
    assert _matches('"abc"', tag)  # weak comparison ignores W/
    assert _matches('W/"x", W/"abc"', tag)  # list of tags
    assert _matches("*", tag)
    assert not _matches('W/"abcd"', tag)
    assert not _matches(None, tag)


# ---- /counts -------------------------------------------------------------------------

def test_counts_present_late_absent_and_last(client, db):
    session = create_session(client, started_minutes_ago=30)  # default threshold = 15
    backdate_open(db, session["id"], 60)
    start = datetime.fromisoformat(session["scheduled_start"])
    s1, s2 = create_student(client, "S1"), create_student(client, "S2", "Student Two")
    create_student(client, "S3")  # enrolled, no scan: absent
    create_student(client, "S4", enroll_default=False)  # not enrolled: not counted
    s5 = create_student(client, "S5")
    client.patch(f"/students/{s5['id']}", json={"is_active": False})  # inactive: not absent

    scan(client, s1["id"], session["id"], occurred_at=iso(start + timedelta(minutes=1)))  # present
    late = scan(client, s2["id"], session["id"])  # 30 min after start: late

    counts = client.get(f"/sessions/{session['id']}/counts").json()
    assert counts == {
        "session_id": session["id"],
        "status": "open",
        "present": 1,
        "late": 1,
        "absent": 1,
        "total": 3,
        "last": {"student_code": "S2", "full_name": "Student Two", "status": "late",
                 "occurred_at": late["record"]["occurred_at"]},
    }
    summary = client.get(f"/sessions/{session['id']}/summary").json()
    assert summary["counts"] == {k: counts[k] for k in ("present", "late", "absent")}


def test_counts_of_empty_session(client):
    session = create_session(client)
    create_student(client, "S1")
    create_student(client, "S2")
    counts = client.get(f"/sessions/{session['id']}/counts").json()
    assert (counts["present"], counts["late"], counts["absent"], counts["total"]) == (0, 0, 2, 2)
    assert counts["last"] is None


def test_counts_for_session_without_course_uses_all_active_students(client, db):
    s1 = create_student(client, "S1", enroll_default=False)
    create_student(client, "S2", enroll_default=False)
    old = old_session(db)
    scan(client, s1["id"], old.id)
    counts = client.get(f"/sessions/{old.id}/counts").json()
    assert (counts["present"], counts["absent"], counts["total"]) == (1, 1, 2)
    assert counts["last"]["student_code"] == "S1"


def test_counts_keep_attendees_who_are_no_longer_expected(client):
    # Pinned definition: present/late count every record, absent = expected with no
    # record, total = present + late + absent (so it can exceed len(/roster), never < 0).
    session = create_session(client)
    course_id = session["course_id"]
    s1, s2, s3 = (create_student(client, code) for code in ("S1", "S2", "S3"))
    scan(client, s1["id"], session["id"])
    scan(client, s2["id"], session["id"])
    assert client.delete(f"/courses/{course_id}/students/{s1['id']}").status_code in (200, 204)
    for student in (s2, s3):
        client.patch(f"/students/{student['id']}", json={"is_active": False})

    counts = client.get(f"/sessions/{session['id']}/counts").json()
    assert (counts["present"], counts["late"], counts["absent"], counts["total"]) == (2, 0, 0, 2)
    summary = client.get(f"/sessions/{session['id']}/summary").json()
    assert summary["counts"] == {"present": 2, "late": 0, "absent": 0}
    assert client.get(f"/sessions/{session['id']}/roster").json() == []


def test_counts_unknown_session_is_404(client):
    response = client.get("/sessions/999/counts")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "SESSION_NOT_FOUND"


# ---- /roster -------------------------------------------------------------------------

def test_roster_lists_enrolled_active_students_by_code(client):
    session = create_session(client)
    s3 = create_student(client, "S3")
    s1 = create_student(client, "S1")
    s2 = create_student(client, "S2")
    create_student(client, "S9", enroll_default=False)  # other course
    client.patch(f"/students/{s2['id']}", json={"is_active": False})
    roster = client.get(f"/sessions/{session['id']}/roster").json()
    assert roster == [{"id": s1["id"], "student_code": "S1"}, {"id": s3["id"], "student_code": "S3"}]


def test_roster_without_course_lists_all_active_students(client, db):
    b = create_student(client, "S2", enroll_default=False)
    a = create_student(client, "S1", enroll_default=False)
    gone = create_student(client, "S3", enroll_default=False)
    client.patch(f"/students/{gone['id']}", json={"is_active": False})
    old = old_session(db)
    roster = client.get(f"/sessions/{old.id}/roster").json()
    assert roster == [{"id": a["id"], "student_code": "S1"}, {"id": b["id"], "student_code": "S2"}]


def test_roster_unknown_session_is_404(client):
    assert client.get("/sessions/999/roster").status_code == 404
