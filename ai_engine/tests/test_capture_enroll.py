import os
import time
import urllib.request

import cv2
import numpy as np

from ai_engine import capture_enroll as ce
from ai_engine.gallery import Gallery, GalleryWatcher
from ai_engine.liveness import LEFT, RIGHT
from ai_engine.stream import FrameHub, start_server


def unit(*v):
    a = np.array(v, np.float32)
    return a / np.linalg.norm(a)


def textured_face(size=160, mean=120):
    rng = np.random.default_rng(1)
    img = rng.integers(mean - 60, mean + 60, (size, size, 3)).astype(np.uint8)
    return img


# ---- pose and quality ----------------------------------------------------------------------

def test_pose_rules():
    assert ce.pose_ok(0.03, "straight") and not ce.pose_ok(0.2, "straight")
    # left_is_positive=True: the person's LEFT is a positive ratio
    assert ce.pose_ok(0.2, LEFT, True) and not ce.pose_ok(0.2, RIGHT, True)
    assert ce.pose_ok(-0.2, RIGHT, True)
    assert not ce.pose_ok(0.05, LEFT, True)  # not turned enough
    assert not ce.pose_ok(0.6, LEFT, True)  # too much: almost a profile


def test_quality_checks():
    good = textured_face()
    assert ce.quality_problem(good, 160) is None
    assert "closer" in ce.quality_problem(good, 80)
    assert "dark" in ce.quality_problem(np.full((160, 160, 3), 20, np.uint8), 160)
    assert "bright" in ce.quality_problem(np.full((160, 160, 3), 240, np.uint8), 160)
    blurry = cv2.GaussianBlur(good, (0, 0), 8)
    assert "Blurry" in ce.quality_problem(blurry, 160)


def test_consistency_catches_a_different_person():
    same = [unit(1, 0.05, 0), unit(1, 0, 0.05), unit(1, 0.03, 0.03)]
    assert ce.consistency_problem(same) is None
    assert "Picture 4" in ce.consistency_problem(same + [unit(0, 1, 0)])


def test_lookalikes_ignores_the_student_and_reports_others():
    g = Gallery()
    g.add("A", "Self", unit(1, 0, 0))
    g.add("B", "Other", unit(0.95, 0.31, 0))
    g.add("C", "Far", unit(0, 0, 1))
    found = ce.lookalikes(g, "A", [unit(1, 0.1, 0)], threshold=0.42)
    assert [c for c, _, _ in found] == ["B"]
    assert ce.lookalikes(g, "A", [unit(0, 1, 0)], threshold=0.99) == []


# ---- the guided session with fake detector / embedder ----------------------------------------

class FakeDetection:
    def __init__(self, ratio, w=160):
        self.x, self.y, self.w, self.h = 40, 40, w, w
        row = np.zeros(15, np.float32)
        row[4], row[6], row[8] = 100, 140, 120 + ratio * 40  # eyes 40 px apart
        self.raw = row


class FakeDetector:
    def __init__(self):
        self.ratio, self.faces = 0.0, 1

    def detect(self, frame):
        return [FakeDetection(self.ratio) for _ in range(self.faces)]


class FakeEmbedder:
    def __init__(self):
        self.n = 0

    def embed(self, frame, det):
        self.n += 1  # slightly different each time, same person
        return unit(1, 0.02 * self.n, 0.01 * (self.n % 3))


def test_guided_session_takes_all_pictures_in_order():
    frame = np.zeros((300, 300, 3), np.uint8)
    frame[40:200, 40:200] = textured_face()
    det, emb = FakeDetector(), FakeEmbedder()
    s, t = ce.Session("S1", "Sample"), 0.0
    poses = {"straight": 0.0, LEFT: 0.2, RIGHT: -0.2}
    while not s.done and t < 100:
        det.ratio = poses[ce.STEPS[s.step].pose] * (1 if ce.LIVENESS_LEFT_IS_POSITIVE else -1)
        ce.process(s, frame, det, emb, t)
        t += 0.3
    assert s.done
    assert [shot.step for shot in s.shots] == [0, 0, 0, 1, 1, 2, 2, 3]


def test_no_picture_with_two_faces_or_wrong_pose():
    frame = np.zeros((300, 300, 3), np.uint8)
    frame[40:200, 40:200] = textured_face()
    det, emb = FakeDetector(), FakeEmbedder()
    s = ce.Session("S1", "Sample")
    det.faces = 2
    for i in range(10):
        ce.process(s, frame, det, emb, i)
    assert s.shots == [] and "one person" in s.message
    det.faces, det.ratio = 1, 0.3  # turned while "look straight" is asked
    for i in range(10):
        ce.process(s, frame, det, emb, 20 + i)
    assert s.shots == []


def test_save_writes_photos_archives_old_and_updates_gallery(tmp_path):
    photos, gpath = tmp_path / "enrollment", tmp_path / "gallery.npz"
    (photos / "S1").mkdir(parents=True)
    (photos / "S1" / "old.jpg").write_bytes(b"x")
    g = Gallery()
    g.add("S1", "Sample", unit(0, 1, 0))
    g.add("S2", "Other", unit(0, 0, 1))
    s = ce.Session("S1", "Sample")
    s.shots = [ce.Shot(np.zeros((50, 50, 3), np.uint8), unit(1, 0, 0), 0) for _ in range(3)]
    written, removed = ce.save(s, g, gpath, photos, replace=True)
    assert (written, removed) == (3, 1)
    assert sorted(p.name for p in (photos / "S1").glob("cam_*.jpg")).__len__() == 3
    assert (photos / "S1" / "_old" / "old.jpg").exists()
    reloaded = Gallery.load(gpath)
    assert reloaded.count("S1") == 3 and reloaded.count("S2") == 1


# ---- gallery hot reload and the raw camera picture -------------------------------------------

def test_gallery_remove_and_watcher_reload(tmp_path):
    path = tmp_path / "g.npz"
    g = Gallery()
    g.add("A", "a", unit(1, 0, 0))
    g.add("A", "a", unit(1, 0.1, 0))
    g.add("B", "b", unit(0, 1, 0))
    assert g.remove("A") == 2 and g.students() == {"B": "b"} and g.top_two(unit(1, 0, 0))[0].code == "B"
    g.save(path)
    w = GalleryWatcher(path, Gallery.load(path), every=0)
    assert w.current()[1] is False
    g.add("C", "c", unit(0, 0, 1))
    time.sleep(0.05)
    g.save(path)
    os.utime(path, (time.time() + 5, time.time() + 5))  # make sure the mtime moves
    fresh, reloaded = w.current()
    assert reloaded and fresh.students() == {"B": "b", "C": "c"}


def test_raw_picture_is_encoded_only_on_request(tmp_path):
    import socket

    hub = FrameHub()
    assert not hub.raw_wanted()
    hub.publish_raw(np.full((48, 64, 3), 128, np.uint8))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = start_server(hub, port)
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/raw.jpg", timeout=3) as reply:
            img = cv2.imdecode(np.frombuffer(reply.read(), np.uint8), cv2.IMREAD_COLOR)
        assert img.shape == (48, 64, 3)
        assert hub.raw_wanted()  # the camera speeds up while enrollment is pulling pictures
    finally:
        server.shutdown()
