import uuid

from tests.conftest import create_session, create_student


def scan(client, student_id, session_id, method="rfid", **extra):
    """Post one device event (a fresh event_id per call unless one is given)."""
    payload = {"student_id": student_id, "session_id": session_id, "method": method,
               "event_id": str(uuid.uuid4()), **extra}
    return client.post("/attendance", json=payload)


def test_first_scan_creates_present_record(client, student, open_session):
    response = scan(client, student["id"], open_session["id"])
    assert response.status_code == 201
    body = response.json()
    assert body["result"] == "created"
    assert body["record"]["status"] == "present"
    assert body["record"]["method"] == "rfid"
    assert body["record"]["event_id"]


def test_arriving_after_threshold_is_late(client, student):
    session = create_session(client, started_minutes_ago=30)  # default threshold = 15
    response = scan(client, student["id"], session["id"])
    assert response.json()["record"]["status"] == "late"


def test_per_session_threshold_overrides_default(client, student):
    session = create_session(client, started_minutes_ago=30, late_after_minutes=45)
    response = scan(client, student["id"], session["id"])
    assert response.json()["record"]["status"] == "present"


def test_second_scan_creates_no_new_row(client, student, open_session):
    first = scan(client, student["id"], open_session["id"])
    second = scan(client, student["id"], open_session["id"], method="rfid")
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["result"] == "already_recorded"
    assert second.json()["record"]["id"] == first.json()["record"]["id"]
    history = client.get("/attendance", params={"session_id": open_session["id"]}).json()
    assert len(history) == 1


def test_same_student_other_method_is_still_duplicate(client, student, open_session):
    scan(client, student["id"], open_session["id"], method="rfid")
    second = scan(client, student["id"], open_session["id"], method="face", liveness_passed=True)
    assert second.json()["result"] == "already_recorded"
    assert second.json()["record"]["method"] == "rfid"  # original method preserved


def test_replayed_event_id_returns_original(client, student, open_session):
    event_id = str(uuid.uuid4())
    first = scan(client, student["id"], open_session["id"], event_id=event_id)
    replay = scan(client, student["id"], open_session["id"], event_id=event_id)
    assert replay.status_code == 200
    assert replay.json()["record"]["id"] == first.json()["record"]["id"]


def test_event_id_reused_for_other_student_conflicts(client, open_session):
    a = create_student(client, "STU001")
    b = create_student(client, "STU002")
    event_id = str(uuid.uuid4())
    assert scan(client, a["id"], open_session["id"], event_id=event_id).status_code == 201
    conflict = scan(client, b["id"], open_session["id"], event_id=event_id)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "EVENT_ID_CONFLICT"


def test_scheduled_session_rejects_attendance(client, student):
    session = create_session(client, open_it=False)
    response = scan(client, student["id"], session["id"])
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SESSION_NOT_OPEN"


def test_closed_session_rejects_attendance(client, student, open_session):
    client.post(f"/sessions/{open_session['id']}/close")
    response = scan(client, student["id"], open_session["id"])
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SESSION_CLOSED"


def test_unknown_student_and_session(client, student, open_session):
    assert scan(client, 999, open_session["id"]).status_code == 404
    assert scan(client, student["id"], 999).status_code == 404


def test_inactive_student_is_rejected(client, student, open_session):
    client.patch(f"/students/{student['id']}", json={"is_active": False})
    response = scan(client, student["id"], open_session["id"])
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "STUDENT_INACTIVE"


def test_face_requires_liveness(client, student, open_session):
    response = scan(client, student["id"], open_session["id"], method="face")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "LIVENESS_REQUIRED"
    failed = scan(client, student["id"], open_session["id"], method="face", liveness_passed=False)
    assert failed.status_code == 422


def test_face_with_liveness_is_recorded_with_method_and_score(client, student, open_session):
    response = scan(
        client, student["id"], open_session["id"], method="face",
        liveness_passed=True, verification_score=0.83, device_id="laptop-cam-1",
    )
    record = response.json()["record"]
    assert record["method"] == "face"
    assert record["verification_score"] == 0.83
    assert record["device_id"] == "laptop-cam-1"


def test_manual_method_is_not_available_yet(client, student, open_session):
    response = scan(client, student["id"], open_session["id"], method="manual")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "METHOD_NOT_SUPPORTED"


def test_future_timestamp_is_rejected(client, student, open_session):
    response = scan(client, student["id"], open_session["id"], occurred_at="2099-01-01T00:00:00Z")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_TIMESTAMP"


def test_history_filters_by_student_and_session(client, open_session):
    a = create_student(client, "STU001")
    b = create_student(client, "STU002")
    scan(client, a["id"], open_session["id"])
    scan(client, b["id"], open_session["id"])
    assert len(client.get("/attendance").json()) == 2
    only_a = client.get("/attendance", params={"student_id": a["id"]}).json()
    assert [r["student_id"] for r in only_a] == [a["id"]]


def test_summary_lists_present_late_and_absent(client):
    session = create_session(client, started_minutes_ago=5)
    a = create_student(client, "STU001", "Present Student")
    create_student(client, "STU002", "Absent Student")
    scan(client, a["id"], session["id"])
    summary = client.get(f"/sessions/{session['id']}/summary").json()
    assert summary["counts"] == {"present": 1, "late": 0, "absent": 1}
    assert summary["present"][0]["full_name"] == "Present Student"
    assert summary["absent"][0]["full_name"] == "Absent Student"
