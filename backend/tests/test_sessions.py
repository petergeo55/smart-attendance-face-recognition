from datetime import datetime, timedelta, timezone

from tests.conftest import create_session, default_catalog, iso


def payload(client, **fields) -> dict:
    """A valid session body (default test course + room) with some fields overridden."""
    course, room = default_catalog(client)
    return {"course_id": course["id"], "classroom_id": room["id"], **fields}


def test_create_session_starts_scheduled(client):
    session = create_session(client, open_it=False)
    assert session["status"] == "scheduled"
    assert session["opened_at"] is None


def test_end_before_start_is_rejected(client):
    now = datetime.now(timezone.utc)
    response = client.post(
        "/sessions",
        json=payload(client, scheduled_start=iso(now), scheduled_end=iso(now - timedelta(hours=1))),
    )
    assert response.status_code == 422
    assert "scheduled_end must be after scheduled_start" in response.text


def test_naive_datetime_is_rejected(client):
    response = client.post(
        "/sessions",
        json=payload(client, scheduled_start="2026-11-12T10:00:00", scheduled_end="2026-11-12T12:00:00"),
    )
    assert response.status_code == 422
    assert "timezone" in response.text


def test_cairo_offset_is_stored_as_utc(client):
    response = client.post(
        "/sessions",
        json=payload(client, title="Cairo time", scheduled_start="2026-11-12T10:00:00+02:00",
                     scheduled_end="2026-11-12T12:00:00+02:00"),
    )
    assert response.status_code == 201
    assert response.json()["scheduled_start"].startswith("2026-11-12T08:00:00")


def test_open_then_close(client):
    session = create_session(client, open_it=False)
    opened = client.post(f"/sessions/{session['id']}/open").json()
    assert opened["status"] == "open" and opened["opened_at"] is not None
    closed = client.post(f"/sessions/{session['id']}/close").json()
    assert closed["status"] == "closed" and closed["closed_at"] is not None


def test_cannot_open_twice_or_reopen(client):
    session = create_session(client)  # already open
    again = client.post(f"/sessions/{session['id']}/open")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "INVALID_SESSION_STATE"
    client.post(f"/sessions/{session['id']}/close")
    reopen = client.post(f"/sessions/{session['id']}/open")
    assert reopen.status_code == 409


def test_cannot_close_a_scheduled_session(client):
    session = create_session(client, open_it=False)
    assert client.post(f"/sessions/{session['id']}/close").status_code == 409


def test_unknown_session_returns_404(client):
    assert client.get("/sessions/999").status_code == 404
    assert client.post("/sessions/999/open").status_code == 404
