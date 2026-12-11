from ai_engine.api_client import ApiClient, Response
from ai_engine.session_monitor import SessionMonitor, view_from_counts

COUNTS = {
    "session_id": 1, "status": "open", "present": 2, "late": 1, "absent": 11, "total": 14,
    "last": {"student_code": "222", "full_name": "x", "status": "present",
             "occurred_at": "2026-11-14T16:25:00+00:00"},
}


def test_view_counts_and_latest_check_in():
    v = view_from_counts(COUNTS, {"222": "Sample Name"})
    assert (v.online, v.total, v.present, v.late, v.registered) == (True, 14, 2, 1, 3)
    assert v.last_label == "Sample Name (222)" and v.last_status == "present"
    assert len(v.last_time) == 5  # local HH:MM


def test_view_last_without_name_and_z_time():
    v = view_from_counts({**COUNTS, "last": {**COUNTS["last"], "student_code": "333",
                                             "occurred_at": "2026-11-14T16:20:00Z"}}, {})
    assert v.last_label == "333" and len(v.last_time) == 5


def test_view_empty_session():
    v = view_from_counts({"present": 0, "late": 0, "absent": 5, "total": 5, "last": None}, {})
    assert v.registered == 0 and v.total == 5 and v.last_label is None


def test_monitor_keeps_numbers_when_server_drops():
    replies = [Response(200, COUNTS), Response(0, {"error": {"code": "UNREACHABLE"}})]
    calls = []

    def server(m, u, p):
        calls.append(u)
        return replies.pop(0)

    monitor = SessionMonitor(ApiClient("http://x", server), 1, {})
    assert monitor.refresh().online
    assert calls[0] == "http://x/sessions/1/counts"
    v = monitor.refresh()
    assert not v.online and v.registered == 3 and v.total == 14


def test_monitor_uses_etag_and_304():
    seen = []

    def server(method, url, payload, headers=None):
        seen.append((headers or {}).get("If-None-Match"))
        if headers and headers.get("If-None-Match") == 'W/"a"':
            return Response(304, {}, {"etag": 'W/"a"'})
        return Response(200, COUNTS, {"ETag": 'W/"a"'})

    monitor = SessionMonitor(ApiClient("http://x", server), 1, {"222": "Sample Name"})
    first, second = monitor.refresh(), monitor.refresh()
    assert seen == [None, 'W/"a"']
    assert first == second and second.online and second.registered == 3


def test_start_session_looks_up_course_and_room_then_opens():
    calls = []

    def server(method, url, payload):
        calls.append((method, url, payload))
        if "/courses?code=" in url:
            return Response(200, {"data": [{"id": 3, "code": "CS101"}]})
        if "/classrooms?name=" in url:
            return Response(200, {"data": [{"id": 4, "name": "Class 204"}]})
        if url.endswith("/sessions"):
            return Response(201, {"id": 7, **payload})
        return Response(200, {"id": 7, "status": "open"})

    session = ApiClient("http://x", server).start_session("cs101", "Class 204", 90)
    assert session["status"] == "open"
    assert calls[1][1] == "http://x/classrooms?name=Class%20204"
    body = calls[2][2]
    assert (body["course_id"], body["classroom_id"]) == (3, 4) and "title" not in body
    assert calls[3][1] == "http://x/sessions/7/open"


def test_start_session_unknown_course_is_a_clear_error():
    import pytest

    from ai_engine.api_client import ApiError

    client = ApiClient("http://x", lambda m, u, p: Response(200, {"data": []}))
    with pytest.raises(ApiError, match="Course 'XX1' not found"):
        client.start_session("XX1", "Room", 60)
