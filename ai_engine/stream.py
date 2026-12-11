"""Serves the camera picture to the browser, so the dashboard can show it (no OpenCV window).

    GET /stream         MJPEG video (use it as <img src="http://127.0.0.1:8001/stream">)
    GET /snapshot.jpg   the latest frame
    GET /status         JSON: what the camera is doing (lecture, message, fps, watchers...)

Standard library only. Listens on 127.0.0.1 (this computer) by default. Limits (config.py):
at most STREAM_MAX_FPS frames per second per viewer and STREAM_MAX_CLIENTS open streams
(one more gets 503), so a forgotten browser tab cannot eat the camera's CPU.
"""

import json
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ai_engine.config import STREAM_MAX_CLIENTS, STREAM_MAX_FPS


class FrameHub:
    """Latest JPEG frame + status, shared between the camera loop and the HTTP clients."""

    def __init__(self, max_fps: float = STREAM_MAX_FPS, max_clients: int = STREAM_MAX_CLIENTS,
                 clock: Callable[[], float] = time.perf_counter) -> None:
        # perf_counter, not monotonic: on Windows monotonic ticks in ~15.6 ms steps, so a
        # 33 ms frame gap sometimes read as 15.6 ms and every other frame was dropped.
        self.max_fps = max_fps
        self.max_clients = max_clients
        self.clock = clock
        self._frame: bytes | None = None
        self._status: dict = {}
        self._seq = 0
        self._published_at: float | None = None  # clock() of the last JPEG
        self._watchers = 0  # open /stream connections
        self._snapshot_wanted: float | None = None  # clock() of the last /snapshot.jpg request
        self.published = 0
        self._raw = None  # newest un-annotated frame (numpy array), see publish_raw()
        self._raw_wanted: float | None = None
        self._cond = threading.Condition()

    def watching(self) -> bool:
        """True if someone wants pictures (an open stream, or a snapshot in the last 5 s)."""
        with self._cond:
            recent = self._snapshot_wanted is not None and self.clock() - self._snapshot_wanted < 5.0
            return self._watchers > 0 or recent

    def frame_due(self) -> bool:
        """Someone is watching AND the last JPEG is at least 1/max_fps old: the camera loop
        skips drawing and encoding otherwise."""
        if not self.watching():
            return False
        with self._cond:
            # 0.5: after a slow analysis frame the next camera frame is often already waiting,
            # so frames come in uneven pairs; a full 1/max_fps gap dropped about 40% of them.
            # The loop itself is already paced (display fps), this only stops bursts.
            return self._published_at is None or self.clock() - self._published_at >= 0.5 / self.max_fps

    def add_watcher(self, delta: int) -> None:
        with self._cond:
            self._watchers += delta

    def try_add_watcher(self) -> bool:
        """Take a stream slot; False when max_clients streams are already open."""
        with self._cond:
            if self._watchers >= self.max_clients:
                return False
            self._watchers += 1
            return True

    def want_snapshot(self) -> None:
        with self._cond:
            self._snapshot_wanted = self.clock()

    def publish_raw(self, frame) -> None:
        """Keep a reference to the newest UN-annotated camera frame (no copy, no encoding).
        It is encoded only when /raw.jpg is requested (camera enrollment on this computer)."""
        with self._cond:
            self._raw = frame

    def raw_wanted(self) -> bool:
        """Someone asked for /raw.jpg in the last 3 s (the camera then runs at full rate)."""
        with self._cond:
            return self._raw_wanted is not None and self.clock() - self._raw_wanted < 3.0

    def raw_jpeg(self) -> bytes | None:
        with self._cond:
            self._raw_wanted = self.clock()
            frame = self._raw
        if frame is None:
            return None
        import cv2

        ok, buffer = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
        return buffer.tobytes() if ok else None

    def publish(self, jpeg: bytes | None, status: dict) -> None:
        """jpeg=None: only the status changed (nobody is watching, or no frame is due)."""
        with self._cond:
            self._status = status
            if jpeg is not None:
                self._frame = jpeg
                self._seq += 1
                self.published += 1  # JPEGs made for viewers (stream_fps in /status)
                self._published_at = self.clock()
                self._cond.notify_all()

    def latest(self) -> tuple[bytes | None, dict]:
        """The newest JPEG and the status, plus the live 'watchers' count."""
        with self._cond:
            return self._frame, {**self._status, "watchers": self._watchers, "jpegs_published": self.published}

    def wait_next(self, seen: int, timeout: float = 2.0) -> tuple[int, bytes | None]:
        with self._cond:
            self._cond.wait_for(lambda: self._seq != seen, timeout)
            return self._seq, self._frame


def make_handler(hub: FrameHub):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:  # keep the camera log readable
            pass

        def _headers(self, code: int, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")  # the dashboard reads /status
            self.end_headers()

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/stream":
                if not hub.try_add_watcher():
                    self._headers(503, "text/plain")
                    self.wfile.write(b"too many viewers")
                    return
                # Everything after taking the slot sits in the try: a browser that is already
                # gone when the headers flush must still give the slot back.
                try:
                    self._headers(200, "multipart/x-mixed-replace; boundary=frame")
                    # Send each new frame unless the last one went out less than 0.8/max_fps
                    # ago (camera frames come in ~33 ms steps: sleeping a full 1/max_fps after
                    # each send made the viewer miss every other frame).
                    seen, sent_at, gap = 0, 0.0, 0.6 / hub.max_fps
                    while True:
                        seen, jpeg = hub.wait_next(seen)
                        if jpeg is None:
                            time.sleep(0.1)
                            continue
                        if time.perf_counter() - sent_at < gap:
                            continue  # too soon for this viewer: skip this frame
                        sent_at = time.perf_counter()
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n")
                        self.wfile.write(f"Content-Length: {len(jpeg)}\r\n\r\n".encode())
                        self.wfile.write(jpeg + b"\r\n")
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return  # the browser closed the page
                finally:
                    hub.add_watcher(-1)
            elif path == "/snapshot.jpg":
                hub.want_snapshot()
                jpeg, _ = hub.latest()
                if jpeg is None:
                    self._headers(503, "text/plain")
                    self.wfile.write(b"camera starting")
                    return
                self._headers(200, "image/jpeg")
                self.wfile.write(jpeg)
            elif path == "/raw.jpg":
                # Full-quality, un-mirrored frame for camera enrollment. Only this computer can
                # ask (the server listens on 127.0.0.1), and nothing is encoded unless asked.
                if self.client_address[0] not in ("127.0.0.1", "::1"):
                    self._headers(403, "text/plain")
                    self.wfile.write(b"local only")
                    return
                jpeg = hub.raw_jpeg()
                if jpeg is None:
                    self._headers(503, "text/plain")
                    self.wfile.write(b"camera starting")
                    return
                self._headers(200, "image/jpeg")
                self.wfile.write(jpeg)
            elif path == "/status":
                _, status = hub.latest()
                self._headers(200, "application/json")
                self.wfile.write(json.dumps(status).encode("utf-8"))
            else:
                self._headers(404, "text/plain")
                self.wfile.write(b"not found")

    return Handler


def start_server(hub: FrameHub, port: int, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(hub))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="camera-stream", daemon=True).start()
    return server
