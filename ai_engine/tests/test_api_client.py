from ai_engine.api_client import ApiClient, AttendanceEvent, AttendanceSender, EventState, Response


class FakeServer:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, method, url, payload):
        self.calls.append((method, url, payload))
        return self.replies.pop(0)


def event():
    return AttendanceEvent("111", 7, 3, 0.81234, "laptop-01")


def test_payload_shape():
    p = event().payload()
    assert p["method"] == "face" and p["liveness_passed"] is True
    assert p["student_id"] == 7 and p["session_id"] == 3 and p["verification_score"] == 0.8123
    assert p["occurred_at"].endswith("+00:00") and len(p["event_id"]) == 36


def test_retry_keeps_same_event_id_until_recorded():
    server = FakeServer([
        Response(0, {"error": {"code": "UNREACHABLE"}}),
        Response(503, {}),
        Response(201, {"result": "created"}),
    ])
    sender = AttendanceSender(ApiClient("http://x", server))
    e = event()
    sender.submit(e)
    sender.flush()
    assert e.state == EventState.PENDING and e.last_error == "UNREACHABLE"
    sender.flush()
    assert e.state == EventState.PENDING
    sender.flush()
    assert e.state == EventState.RECORDED and e.result == "created" and e.attempts == 3
    assert len({call[2]["event_id"] for call in server.calls}) == 1
    sender.flush()
    assert len(server.calls) == 3  # recorded events are not sent again


def test_already_recorded_counts_as_recorded():
    sender = AttendanceSender(ApiClient("http://x", FakeServer([Response(200, {"result": "already_recorded"})])))
    e = event()
    sender.submit(e)
    sender.flush()
    assert e.state == EventState.RECORDED and e.result == "already_recorded"


def test_4xx_is_final():
    server = FakeServer([Response(409, {"error": {"code": "SESSION_CLOSED", "message": "x"}})])
    sender = AttendanceSender(ApiClient("http://x", server))
    e = event()
    sender.submit(e)
    sender.flush()
    sender.flush()
    assert e.state == EventState.REJECTED and e.last_error == "SESSION_CLOSED"
    assert len(server.calls) == 1


def test_student_ids_by_code():
    server = FakeServer([Response(200, {"data": [{"student_code": "111", "id": 1},
                                                 {"student_code": "222", "id": 2}]})])
    assert ApiClient("http://x/", server).student_ids_by_code() == {"111": 1, "222": 2}
    assert server.calls[0][1] == "http://x/students?active_only=true&skip=0&limit=500"


def test_get_sends_if_none_match_and_uses_cached_body_on_304():
    seen = []

    def server(method, url, payload, headers=None):
        seen.append((headers or {}).get("If-None-Match"))
        if headers and headers.get("If-None-Match") == 'W/"v1"':
            return Response(304, {}, {"etag": 'W/"v1"'})
        return Response(200, {"data": [{"student_code": "S1", "id": 1}]}, {"ETag": 'W/"v1"'})

    client = ApiClient("http://x", server)
    assert client.roster(4) == ({"S1": 1}, True)
    assert client.roster(4) == ({"S1": 1}, False)  # 304: unchanged, cached body
    assert seen == [None, 'W/"v1"']


def test_etag_is_kept_per_path():
    seen = []

    def server(method, url, payload, headers=None):
        seen.append((url, (headers or {}).get("If-None-Match")))
        return Response(200, {"present": 0}, {"etag": f'W/"{url[-8:]}"'})

    client = ApiClient("http://x", server)
    client.counts(1)
    client.counts(2)
    client.counts(1)
    assert seen[2] == ("http://x/sessions/1/counts", 'W/"1/counts"')
    assert seen[1][1] is None


def test_three_argument_transport_still_works_without_etags():
    replies = [Response(200, {"data": []}, {"etag": 'W/"x"'}), Response(200, {"data": [1]})]
    client = ApiClient("http://x", lambda m, u, p: replies.pop(0))
    assert client._get("/a") == [] and client._get("/a") == [1]


def test_304_without_a_cached_body_is_an_error():
    import pytest

    from ai_engine.api_client import ApiError

    client = ApiClient("http://x", lambda m, u, p, headers=None: Response(304, {}))
    with pytest.raises(ApiError, match="HTTP 304"):
        client.counts(1)


def test_urllib_transport_handles_real_etag_and_304():
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from ai_engine.api_client import urllib_transport

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.headers.get("If-None-Match") == 'W/"abc"':
                self.send_response(304)
                self.send_header("ETag", 'W/"abc"')
                self.end_headers()
                return
            body = json.dumps([{"id": 9, "student_code": "20260001"}]).encode()
            self.send_response(200)
            self.send_header("ETag", 'W/"abc"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = ApiClient(f"http://127.0.0.1:{server.server_address[1]}", urllib_transport(3))
        assert client.roster(1) == ({"20260001": 9}, True)
        assert client.roster(1) == ({"20260001": 9}, False)
    finally:
        server.shutdown()
