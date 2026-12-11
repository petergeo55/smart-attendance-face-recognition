import numpy as np
import pytest

from ai_engine.camera import CameraError, open_capture, parse_source
from ai_engine.detector import Detection
from ai_engine.enroll import enroll_folder, read_students_csv


def test_parse_source():
    assert parse_source("0") == 0
    assert parse_source(" 2 ") == 2
    assert parse_source("http://192.168.1.5:4747/video") == "http://192.168.1.5:4747/video"
    assert parse_source("clip.mp4") == "clip.mp4"


def test_unreadable_camera_raises_clear_error(tmp_path):
    with pytest.raises(CameraError, match="Could not read"):
        open_capture(str(tmp_path / "missing.mp4"))


class FakeDetector:
    """Returns no face for images whose first pixel is 0, one face otherwise."""

    def detect(self, frame):
        if frame[0, 0, 0] == 0:
            return []
        return [Detection(0, 0, 10, 10, 0.99, np.zeros(15, dtype=np.float32))]


class FakeEmbedder:
    def embed(self, frame, detection):
        v = np.zeros(4, dtype=np.float32)
        v[int(frame[0, 0, 0]) % 4] = 1.0
        return v


def fake_images(tmp_path, layout):
    for folder, files in layout.items():
        (tmp_path / folder).mkdir()
        for name in files:
            (tmp_path / folder / name).write_bytes(b"x")


def fake_loader(path):
    value = {"face.jpg": 1, "face2.png": 2, "noface.jpg": 0}.get(path.name)
    return None if value is None else np.full((4, 4, 3), value, dtype=np.uint8)


def test_enrollment_report(tmp_path):
    fake_images(tmp_path, {
        "111": ["face.jpg", "face2.png", "noface.jpg", "broken.jpg", "notes.txt"],
        "999": ["face.jpg"],   # not in the CSV
        "333": [],             # empty folder
    })
    students = {"111": "Alice", "222": "Bob", "333": "Carol"}
    gallery, report = enroll_folder(tmp_path, students, FakeDetector(), FakeEmbedder(), fake_loader)

    assert report.enrolled == {"111": 2}
    assert len(gallery) == 2
    assert report.missing_photos == ["222", "333"]
    joined = " | ".join(report.warnings)
    assert "no face found" in joined and "could not read" in joined
    assert "999" in joined and "333: no photos" in joined


def test_read_students_csv_with_bom(tmp_path):
    csv_path = tmp_path / "s.csv"
    csv_path.write_bytes("﻿student_code,full_name\n20260001, Sample Name \n".encode("utf-8"))
    assert read_students_csv(csv_path) == {"20260001": "Sample Name"}


def test_read_students_csv_prefers_english_name(tmp_path):
    csv_path = tmp_path / "students.csv"
    csv_path.write_text(
        "student_code,full_name,name_en\n111,سامي,Sample Name\n222,منى,\n", encoding="utf-8-sig"
    )
    assert read_students_csv(csv_path) == {"111": "Sample Name", "222": "منى"}


def test_display_label_falls_back_to_id_for_arabic():
    from ai_engine.gallery import display_label

    assert display_label("Sample Name", "111") == "Sample Name (111)"
    assert display_label("منى", "222") == "222"
    assert display_label(None, "333") == "333"
