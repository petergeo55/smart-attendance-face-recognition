"""Newest-frame grabber, MJPG camera settings, idle motion gate, /status counters."""

import threading
import time

import cv2
import numpy as np
import pytest

from ai_engine import camera
from ai_engine.camera import LatestFrameReader, is_live, open_capture


class FakeCapture:
    """Delivers frames 1..n as fast as asked, then blocks until `more` is set, then ends."""

    def __init__(self, n: int):
        self.n, self.i = n, 0
        self.more = threading.Event()
        self.released = False

    def read(self):
        if self.i >= self.n:
            self.more.wait(5)
            return False, None
        self.i += 1
        return True, np.full((2, 2, 3), self.i, np.uint8)

    def release(self):
        self.released = True


def wait_until(condition, timeout=2.0):
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        time.sleep(0.005)
    assert condition()


def test_reader_returns_the_newest_frame_and_drops_older_ones():
    cap = FakeCapture(5)
    reader = LatestFrameReader(cap).start()
    wait_until(lambda: reader.grabbed == 5)
    ok, frame = reader.read(timeout=1)
    assert ok and frame[0, 0, 0] == 5 and reader.dropped == 4
    assert 0 <= reader.last_frame_age < 2
    ok, frame = reader.read(timeout=0.05)  # nothing new yet: no frame is returned twice
    assert not ok and frame is None
    cap.more.set()  # the camera ends
    assert reader.read(timeout=1) == (False, None)
    reader.release()
    assert cap.released


def test_reader_for_a_video_file_drops_nothing():
    cap = FakeCapture(4)
    reader = LatestFrameReader(cap, live=False).start()
    got = [int(reader.read(timeout=1)[1][0, 0, 0]) for _ in range(4)]
    assert got == [1, 2, 3, 4] and reader.dropped == 0
    cap.more.set()
    assert reader.read(timeout=1)[0] is False
    reader.release()


class StuckCapture:
    """Second read() hangs until `unblock` is set (a USB/Wi-Fi camera that stalled)."""

    def __init__(self):
        self.unblock = threading.Event()
        self.reads = 0
        self.in_read = False
        self.released = False
        self.released_during_read = False

    def read(self):
        self.in_read = True
        self.reads += 1
        if self.reads > 1:
            self.unblock.wait(5)
        self.in_read = False
        return True, np.zeros((2, 2, 3), np.uint8)

    def release(self):
        self.released_during_read |= self.in_read
        self.released = True


def test_release_never_releases_the_capture_while_the_grabber_is_inside_read():
    cap = StuckCapture()
    reader = LatestFrameReader(cap).start()
    wait_until(lambda: cap.reads == 2 and cap.in_read)
    reader.release(wait=0.1)  # gives up waiting: must not touch the capture yet
    assert not cap.released
    cap.unblock.set()  # read() returns: the grabber sees _stop and releases it itself
    wait_until(lambda: cap.released)
    assert not cap.released_during_read
    wait_until(lambda: not reader._thread.is_alive())


def test_last_frame_age_before_first_frame_is_none():
    cap = FakeCapture(0)
    reader = LatestFrameReader(cap)
    assert reader.last_frame_age is None
    cap.more.set()


def test_is_live():
    assert is_live("0") and is_live(1) and is_live("http://192.168.1.5:4747/video")
    assert not is_live("clip.mp4")


def test_device_index_asks_for_mjpg_and_a_one_frame_buffer(monkeypatch):
    calls = []

    class FakeVideoCapture:
        def __init__(self, *args):
            pass

        def set(self, prop, value):
            calls.append((prop, value))
            return True

        def isOpened(self):
            return True

        def read(self):
            return True, np.zeros((2, 2, 3), np.uint8)

    monkeypatch.setattr(camera.cv2, "VideoCapture", FakeVideoCapture)
    open_capture("0")
    props = dict(calls)
    assert props[cv2.CAP_PROP_FOURCC] == cv2.VideoWriter_fourcc(*"MJPG")
    assert props[cv2.CAP_PROP_BUFFERSIZE] == 1
    assert [p for p, _ in calls].index(cv2.CAP_PROP_FOURCC) < [p for p, _ in calls].index(cv2.CAP_PROP_FRAME_WIDTH)


# ---- idle motion gate ---------------------------------------------------------------------
def test_motion_level_of_still_and_changed_pictures():
    from ai_engine.attend import motion_level, small_gray

    still = np.full((720, 1280, 3), 100, np.uint8)
    a = small_gray(still)
    assert a.shape == (90, 160) and motion_level(a, small_gray(still.copy())) == 0.0
    moved = still.copy()
    moved[:, :640] = 200  # half the picture changes by 100
    assert motion_level(a, small_gray(moved)) == pytest.approx(50, abs=1)


def test_motion_gate_heartbeat_when_still_every_frame_when_moving():
    from ai_engine.attend import MotionGate

    gate = MotionGate(threshold=3.0, heartbeat=2.0)
    still = np.full((90, 160, 3), 80, np.uint8)
    # 9 frames at 3 fps = 3 s of an empty room
    decisions = [gate.should_detect(still, i / 3) for i in range(9)]
    t = 3.0
    assert decisions == [True, False, False, False, False, False, True, False, False]
    noisy = still.copy()
    noisy[::2] += 2  # sensor noise: mean change 1.0, still counts as no motion
    assert not gate.should_detect(noisy, t)
    person = still.copy()
    person[20:80, 50:110] = 230
    assert gate.should_detect(person, t + 0.1)  # someone walked in: detect at once
    gate.reset()
    assert gate.should_detect(person, t + 0.2)  # after a reset the first frame always runs


def test_motion_threshold_lives_in_config():
    from ai_engine import config

    assert 0 < config.MOTION_THRESHOLD < 20 and config.IDLE_HEARTBEAT_SECONDS == 2.0


# ---- /status counters ---------------------------------------------------------------------
def test_observe_counts_detect_and_sface_calls_and_stats_per_minute():
    from ai_engine.attend import LoopStats, observe
    from ai_engine.detector import Detection
    from ai_engine.gallery import Gallery

    class Detector:
        def __init__(self, n):
            self.n = n

        def detect(self, frame):
            return [Detection(0, 0, 100, 100, 0.9, np.zeros(15, np.float32))] * self.n

    class Embedder:
        def embed(self, frame, d):
            return np.array([1, 0], np.float32)

    gallery = Gallery()
    gallery.add("S1", "S1", np.array([1, 0], np.float32))
    stats = LoopStats()
    frame = np.zeros((4, 4, 3), np.uint8)
    for _ in range(3):
        observe(frame, Detector(2), Embedder(), gallery, 0.4, 0.05, stats=stats)  # 1 SFace per frame
    observe(frame, Detector(2), Embedder(), gallery, 0.4, 0.05, recognize=False, stats=stats)
    observe(frame, Detector(0), Embedder(), gallery, 0.4, 0.05, stats=stats)
    assert (stats.detect_calls, stats.sface_calls) == (5, 3)
    stats.frames = 5
    stats.publish(wall=30.0)
    snap = stats.snapshot()
    assert snap["detect_calls_per_min"] == 10.0 and snap["sface_calls_per_min"] == 6.0
    assert {"fps", "frame_ms", "cpu_cores"} <= snap.keys()
    assert stats.detect_calls == 0  # counters restart for the next window


def test_camera_status_has_frame_age_and_loop_stats():
    import argparse

    from ai_engine.attend import CameraApp, LoopStats, camera_status
    from ai_engine.gallery import Gallery

    app = CameraApp(argparse.Namespace(eval=None, device_id="t"), Gallery(), None)
    status = camera_status(app, None, LoopStats(), 0.04321)
    assert status["last_frame_age"] == 0.043 and status["session_id"] is None
    assert status["server_online"] is True and "sface_calls_per_min" in status
    assert camera_status(app, None, LoopStats(), None)["last_frame_age"] is None
