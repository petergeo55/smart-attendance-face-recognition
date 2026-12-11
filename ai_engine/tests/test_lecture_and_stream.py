import json
import socket
import threading
import time
import urllib.error
import urllib.request

from ai_engine.api_client import ApiClient, Response
from ai_engine.lecture import LectureFollower, pick_latest_open
from ai_engine.stream import FrameHub, start_server


def test_follows_the_most_recently_opened_lecture():
    sessions = [
        {"id": 1, "status": "open", "opened_at": "2026-11-14T10:00:00Z", "classroom_id": 1},
        {"id": 2, "status": "open", "opened_at": "2026-11-14T11:00:00Z", "classroom_id": 2},
        {"id": 3, "status": "closed", "opened_at": "2026-11-14T12:00:00Z", "classroom_id": 1},
    ]
    assert pick_latest_open(sessions)["id"] == 2
    assert pick_latest_open(sessions, classroom_id=1)["id"] == 1
    assert pick_latest_open([s for s in sessions if s["id"] == 3]) is None
    assert pick_latest_open([]) is None


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_stream_server_serves_snapshot_and_status():
    hub, port = FrameHub(), free_port()
    server = start_server(hub, port)
    try:
        base = f"http://127.0.0.1:{port}"
        try:
            urllib.request.urlopen(base + "/snapshot.jpg", timeout=3)
            raise AssertionError("expected 503 before the first frame")
        except urllib.error.HTTPError as error:
            assert error.code == 503
        hub.publish(b"\xff\xd8fakejpeg", {"session_id": 7, "message": "Turn your head LEFT"})
        with urllib.request.urlopen(base + "/snapshot.jpg", timeout=3) as reply:
            assert reply.read() == b"\xff\xd8fakejpeg"
        with urllib.request.urlopen(base + "/status", timeout=3) as reply:
            assert reply.headers["Access-Control-Allow-Origin"] == "*"
            status = json.loads(reply.read())
            assert status["session_id"] == 7 and status["watchers"] == 0
        with urllib.request.urlopen(base + "/stream", timeout=3) as reply:
            assert reply.headers["Content-Type"].startswith("multipart/x-mixed-replace")
            assert b"--frame" in reply.read(64)
    finally:
        server.shutdown()


# ---- lecture follower ---------------------------------------------------------------------
OPEN_5 = {"id": 5, "status": "open", "opened_at": "2026-11-14T10:00:00Z", "course_id": 1,
          "classroom_id": 1, "title": "Sample lecture", "course": {"code": "CS101"},
          "classroom": {"name": "Class 204"}, "scheduled_start": "2026-11-14T10:00:00Z",
          "scheduled_end": "2026-11-14T12:00:00Z"}


class FakeApi:
    """In-memory backend. hang=True: every request blocks until release() (a server that
    accepts the connection but never answers)."""

    def __init__(self):
        self.sessions = [OPEN_5]
        self.roster = [{"id": 1, "student_code": "S1"}, {"id": 2, "student_code": "S2"}]
        self.recorded = []
        self.down = False
        self.hang = False
        self.gate = threading.Event()
        self.calls = []

    def release(self):
        self.gate.set()

    def urls(self, suffix):
        return [u for _, u in self.calls if u.endswith(suffix)]

    def __call__(self, method, url, payload, headers=None):
        self.calls.append((method, url))
        if self.hang:
            self.gate.wait(10)
            return Response(0, {"error": {"code": "UNREACHABLE"}})
        if self.down:
            return Response(0, {"error": {"code": "UNREACHABLE"}})
        path = url.removeprefix("http://x")
        if path.startswith("/sessions?"):
            return Response(200, {"data": self.sessions})
        if path.endswith("/roster"):
            etag = f'W/"{len(self.roster)}"'
            if headers and headers.get("If-None-Match") == etag:
                return Response(304, {}, {"etag": etag})
            return Response(200, {"data": list(self.roster)}, {"etag": etag})
        if path.startswith("/attendance?"):
            return Response(200, {"data": self.recorded})
        if path.endswith("/counts"):
            return Response(200, {"session_id": 5, "status": "open", "present": 0, "late": 0,
                                  "absent": 2, "total": 2, "last": None})
        if method == "POST":
            return Response(201, {"result": "created"})
        return Response(404, {})


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def follower_for(api, **kw):
    clock = Clock()
    return LectureFollower(ApiClient("http://x", api), clock=clock, log=lambda m: None, **kw), clock


def test_follower_loads_lecture_with_roster_and_already_recorded():
    api = FakeApi()
    api.recorded = [{"student_id": 2}]
    follower, _ = follower_for(api)
    follower.step()
    target, lecture = follower.state()
    assert target["id"] == 5 and lecture.id == 5 and follower.online
    assert lecture.ids == {"S1": 1, "S2": 2} and lecture.enrolled == {1, 2} and lecture.already == {2}
    assert api.urls("/sessions/5/roster")
    assert not any("/students" in u or "/courses/" in u for _, u in api.calls)  # no full lists


def test_failed_lecture_load_backs_off_instead_of_retrying_every_frame():
    api = FakeApi()
    follower, clock = follower_for(api)
    follower.refresh()
    api.down = True
    for _ in range(30):  # 30 rounds within about 1 second
        follower.step(poll=False)
        clock.t += 0.033
    assert len(api.urls("/roster")) == 1 and follower.failed_id == 5 and follower.retry_delay == 2.0
    clock.t += 2.0  # time passes: the next try is allowed, and the delay doubles
    follower.step(poll=False)
    assert follower.retry_delay == 4.0
    for _ in range(10):
        clock.t += 60
        follower.step(poll=False)
    assert follower.retry_delay == 60.0  # capped
    api.down = False
    clock.t += 60
    follower.step(poll=False)
    assert follower.ready().id == 5 and follower.failed_id is None and follower.retry_delay == 2.0


def test_roster_refresh_every_60_s_uses_etag():
    api = FakeApi()
    follower, clock = follower_for(api)
    follower.step()
    lecture = follower.ready()
    clock.t += 30
    follower.step()
    assert len(api.urls("/roster")) == 1  # not due yet
    clock.t += 31
    follower.step()
    assert len(api.urls("/roster")) == 2 and lecture.ids == {"S1": 1, "S2": 2}  # 304: unchanged
    api.roster.append({"id": 3, "student_code": "S3"})
    clock.t += 61
    follower.step()
    assert follower.ready() is lecture  # same object, roster swapped in place
    assert lecture.ids["S3"] == 3 and 3 in lecture.enrolled


def test_closing_the_lecture_drops_it_and_fixed_mode_never_polls():
    api = FakeApi()
    follower, _ = follower_for(api)
    follower.step()
    api.sessions = []
    follower.step()
    assert follower.state() == (None, None)

    api2 = FakeApi()
    fixed, _ = follower_for(api2, fixed=OPEN_5)
    fixed.step(poll=False)
    fixed.step()
    assert fixed.ready().id == 5
    assert not any(u.startswith("http://x/sessions?") for _, u in api2.calls)


def make_app(api):
    import argparse

    from ai_engine.attend import CameraApp
    from ai_engine.gallery import Gallery

    args = argparse.Namespace(eval=None, device_id="t")
    return CameraApp(args, Gallery(), ApiClient("http://x", api))


def test_camera_app_swaps_in_ready_lecture_and_shows_loading():
    api = FakeApi()
    follower, _ = follower_for(api)
    app = make_app(api)
    follower.refresh()  # target known, lecture not loaded yet
    app.follow(follower)
    assert app.lecture is None and app.hud.title == "Loading lecture #5"
    follower.step(poll=False)
    app.follow(follower)
    assert app.lecture is follower.ready() and app.monitor is not None
    assert app.skip_reason("S1") is None
    assert app.skip_reason("S9") == "is not enrolled in CS101"
    api.sessions = []
    follower.step()
    app.follow(follower)
    assert app.lecture is None and app.hud.title == "No lecture open"
    app.stop()


def test_frame_loop_never_waits_for_a_hanging_server():
    """The per-frame logic (follow / switch / handle / hud) stays fast while every HTTP
    request hangs: all network I/O lives in background threads."""
    import numpy as np

    from ai_engine.attend import draw
    from ai_engine.tracker import FaceObservation

    api = FakeApi()
    follower, _ = follower_for(api, interval=0.01)
    follower.step()  # healthy at startup
    app = make_app(api)
    app.sender.start()
    api.hang = True  # from now on the server accepts requests but never answers
    follower.start()
    frame = np.zeros((720, 1280, 3), np.uint8)
    face = [FaceObservation(500, 200, 200, 200, code="S1", name="S1", similarity=0.9, turn_ratio=0.0)]
    from ai_engine.attend import Hud
    from ai_engine.session_monitor import SessionView

    # OpenCV's first calls (resize, each font size) are slow warm-up, not network waits.
    draw(frame, face, app.tracker, Hud("t", "s", SessionView(last_label="S1", last_time="10:00")), 1280)

    def one_frame():
        t0 = time.perf_counter()
        app.follow(follower)
        app.handle(face)
        draw(frame, face, app.tracker, app.hud, 1280)
        return time.perf_counter() - t0

    try:
        assert one_frame() < 0.05  # switches to the lecture; the monitor thread starts and hangs
        assert app.lecture is not None
        time.sleep(0.1)  # follower and monitor are now blocked inside requests
        worst = max(one_frame() for _ in range(20))
        assert worst < 0.05, worst
        with follower._lock:  # the lecture goes away: switch while the monitor is stuck
            follower._target = follower._ready = None
        assert one_frame() < 0.05 and app.lecture is None
        assert not api.gate.is_set()  # the server really was hanging the whole time
    finally:
        api.release()
        follower.stop()
        app.stop()


# ---- stream limits ------------------------------------------------------------------------
def test_stream_refuses_a_fourth_viewer_and_reports_watchers():
    hub, port = FrameHub(max_clients=3), free_port()
    server = start_server(hub, port)
    base = f"http://127.0.0.1:{port}"
    streams = []
    try:
        hub.publish(b"\xff\xd8x", {"session_id": None})
        for _ in range(3):
            streams.append(urllib.request.urlopen(base + "/stream", timeout=3))
        try:
            urllib.request.urlopen(base + "/stream", timeout=3)
            raise AssertionError("expected 503 for the 4th viewer")
        except urllib.error.HTTPError as error:
            assert error.code == 503
        with urllib.request.urlopen(base + "/status", timeout=3) as reply:
            assert json.loads(reply.read())["watchers"] == 3
    finally:
        for s in streams:
            s.close()
        server.shutdown()


class GoneBrowser:
    """A socket writer whose peer has already disconnected."""

    def write(self, data):
        raise ConnectionAbortedError("peer closed")

    def flush(self):
        pass


def test_stream_gives_the_slot_back_when_the_header_write_fails():
    from ai_engine.stream import make_handler

    hub = FrameHub(max_clients=3)
    Handler = make_handler(hub)
    for _ in range(3):  # three browsers that left before the 200 headers flushed
        handler = Handler.__new__(Handler)  # no real socket: drive do_GET directly
        handler.path, handler.command = "/stream", "GET"
        handler.request_version, handler.requestline = "HTTP/1.1", "GET /stream HTTP/1.1"
        handler.client_address, handler.wfile = ("127.0.0.1", 0), GoneBrowser()
        handler.do_GET()
    assert hub.latest()[1]["watchers"] == 0
    assert not hub.watching()  # so the camera loop stops encoding JPEGs
    assert hub.try_add_watcher()  # a healthy viewer still gets a slot


def test_stream_sends_at_most_max_fps():
    hub, port = FrameHub(max_fps=10), free_port()
    server = start_server(hub, port)
    stop = threading.Event()

    def camera():  # publishes about 100 frames per second
        while not stop.is_set():
            hub.publish(b"\xff\xd8frame", {})
            time.sleep(0.01)

    threading.Thread(target=camera, daemon=True).start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/stream", timeout=3) as reply:
            data, t0 = b"", time.monotonic()
            while time.monotonic() - t0 < 1.0:
                data += reply.read1(4096)
        assert 3 <= data.count(b"--frame") <= 17  # at most 1/0.6 x max_fps (bursts allowed)
    finally:
        stop.set()
        server.shutdown()


def test_frame_due_only_when_watched_and_not_too_soon():
    clock = Clock()
    hub = FrameHub(max_fps=10, clock=clock)
    assert not hub.frame_due()  # nobody watching: no drawing, no JPEG
    hub.add_watcher(1)
    assert hub.frame_due()
    hub.publish(b"j", {})
    clock.t += 0.05
    assert not hub.frame_due()
    clock.t += 0.06
    assert hub.frame_due()
    hub.add_watcher(-1)
    hub.want_snapshot()
    assert hub.frame_due()
    clock.t += 6
    assert not hub.frame_due()
