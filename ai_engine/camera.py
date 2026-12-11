"""Camera access. One setting selects the source:

    0                              laptop webcam (1 = the next camera, ...)
    http://192.168.1.5:4747/video  DroidCam over Wi-Fi (the phone's IP and port)
    video.mp4                      a video file (handy for testing)

If DroidCam's Windows client is installed and connected by USB or Wi-Fi, it also shows
up as an ordinary camera number, so try 1 or 2 as well.
"""

import sys
import threading
import time
from collections import deque
from collections.abc import Callable

import cv2


class CameraError(RuntimeError):
    pass


def parse_source(value: str | int) -> int | str:
    """'0' -> 0 (camera index); anything else stays a URL or file path."""
    text = str(value).strip()
    return int(text) if text.isdigit() else text


def is_live(source: str | int) -> bool:
    """A camera (index or network stream), not a video file."""
    source = parse_source(source)
    return isinstance(source, int) or "://" in source


def _open_index(index: int, backend: int, width: int, height: int):
    capture = cv2.VideoCapture(index, backend)
    # MJPG before the size: raw YUY2 at 1280x720 often caps USB webcams at 5-10 fps.
    capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # keep at most one stale frame in the driver
    capture.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    capture.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    ok, _ = capture.read() if capture.isOpened() else (False, None)
    if not ok:
        capture.release()
        return None
    return capture


def backends() -> list[int]:
    """Windows: Media Foundation first. Measured on the team laptop's webcam (2026-11-15):
    DirectShow refused MJPG and fell back to YUY2 at only 10 fps (1280x720 and 640x480 alike),
    while Media Foundation delivered 30 fps at 1280x720. DirectShow stays as the fallback."""
    if sys.platform == "win32":
        return [cv2.CAP_MSMF, cv2.CAP_DSHOW]
    return [cv2.CAP_ANY]


def open_capture(source: str | int, width: int = 1280, height: int = 720) -> cv2.VideoCapture:
    source = parse_source(source)
    capture = None
    if isinstance(source, int):
        for backend in backends():
            capture = _open_index(source, backend, width, height)
            if capture is not None:
                break
    else:
        capture = cv2.VideoCapture(source)
        ok, _ = capture.read() if capture.isOpened() else (False, None)
        if not ok:
            capture.release()
            capture = None

    if capture is None:
        raise CameraError(
            f"Could not read from camera source {source!r}. Try another number (0, 1, 2), "
            "close other apps using the camera, or check the DroidCam URL."
        )
    return capture


class LatestFrameReader:
    """Grabs frames in a background thread and keeps only the newest one.

    The camera keeps delivering at its own rate (often 30 fps) while the pipeline runs at
    10-15 fps; without this the driver queue fills up and the program works on frames that
    are up to a second old, so liveness instructions lag behind the person.
    live=False (a video file): no frame is dropped, the grabber waits for each read().
    """

    def __init__(self, capture, live: bool = True, clock: Callable[[], float] = time.monotonic) -> None:
        self.capture = capture
        self.live = live
        self.clock = clock
        self.grabbed = 0  # frames read from the camera
        self.dropped = 0  # frames replaced before anyone read them
        self._frame = None
        self._recent: deque = deque(maxlen=4)  # (seq, frame) for the display thread
        self._seq = 0
        self._seen = 0
        self._at: float | None = None  # clock() when the newest frame arrived
        self._ended = False
        self._stop = False
        self._done = False  # the grabber thread has left capture.read() for good
        self._grabber_releases = False  # release() timed out: the grabber releases instead
        self._cond = threading.Condition()
        self._thread: threading.Thread | None = None

    def start(self) -> "LatestFrameReader":
        self._thread = threading.Thread(target=self._run, name="camera-grabber", daemon=True)
        self._thread.start()
        return self

    def _run(self) -> None:
        try:
            self._grab()
        finally:
            with self._cond:
                self._done = True
                release = self._grabber_releases
            if release:
                self.capture.release()

    def _grab(self) -> None:
        while True:
            with self._cond:
                if not self.live:  # a file: wait until the previous frame was taken
                    self._cond.wait_for(lambda: self._stop or self._seen == self._seq)
                if self._stop:
                    return
            ok, frame = self.capture.read()
            with self._cond:
                if not ok:
                    self._ended = True
                    self._cond.notify_all()
                    return
                if self._seq != self._seen:
                    self.dropped += 1
                self._frame, self._at = frame, self.clock()
                self._seq += 1
                self._recent.append((self._seq, frame))
                self.grabbed += 1
                self._cond.notify_all()

    def read(self, timeout: float = 5.0):
        """(True, newest frame not returned before), or (False, None) when the source ended
        or nothing arrived within `timeout` seconds."""
        with self._cond:
            self._cond.wait_for(lambda: self._seq != self._seen or self._ended, timeout)
            if self._seq == self._seen:
                return False, None
            self._seen = self._seq
            self._cond.notify_all()
            return True, self._frame

    def frames_since(self, seq: int, timeout: float = 1.0) -> list:
        """Every buffered frame newer than `seq` as [(seq, frame), ...] (oldest first, at most
        4), waiting up to `timeout` for one. Unlike read() it marks nothing as read. Some
        webcams (Media Foundation) deliver 30 fps in pairs ~9 ms apart; the display thread
        shows both frames of a pair instead of only the newest."""
        with self._cond:
            self._cond.wait_for(lambda: self._seq != seq or self._ended, timeout)
            return [(s, f) for s, f in self._recent if s > seq]

    def wait_newer(self, seq: int, timeout: float = 1.0):
        """(sequence number, frame) of a frame newer than `seq`, WITHOUT marking it as read
        for read() (the display thread uses this; the analysis loop keeps using read()).
        Returns (seq, None) on timeout or end of the source."""
        with self._cond:
            self._cond.wait_for(lambda: self._seq != seq or self._ended, timeout)
            if self._seq == seq:
                return seq, None
            return self._seq, self._frame

    @property
    def last_frame_age(self) -> float | None:
        """Seconds since the newest frame arrived (None before the first one)."""
        with self._cond:
            return None if self._at is None else self.clock() - self._at

    def release(self, wait: float = 2.0) -> None:
        """Stop the grabber, then release the capture. cv2.VideoCapture is not thread-safe:
        if the grabber is still inside read() after `wait` s, it releases the capture itself
        once read() returns (it is a daemon thread, so it never blocks exit)."""
        with self._cond:
            self._stop = True
            self._cond.notify_all()
        if self._thread is not None:
            self._thread.join(wait)
        with self._cond:
            if self._thread is not None and not self._done:
                self._grabber_releases = True
                return
        self.capture.release()
