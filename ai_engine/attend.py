"""Attendance from the camera: recognize -> head-turn liveness -> POST /attendance.

From the project root, with the backend running:

    python -m ai_engine.attend --follow --serve 8001     what Start Demo runs: no window, the
                                                         picture shows in the dashboard, and the
                                                         camera records for the lecture opened there
    python -m ai_engine.attend --course "CCE 311" --room "Class 204"   new lecture now, own window
    python -m ai_engine.attend --session 3                             an existing open session
    python -m ai_engine.attend --follow --room "Class 204"             only lectures in this room
    ... --camera 1 | --camera http://PHONE_IP:4747/video               another camera / DroidCam

Liveness evaluation (nothing is sent to the API; each try is logged for APCER/BPCER):

    python -m ai_engine.attend --eval genuine     a real person, following the instructions
    python -m ai_engine.attend --eval print       a printed photo held in front of the camera
    python -m ai_engine.attend --eval screen      a photo shown on a phone/tablet screen
    python -m ai_engine.attend --eval video       a recorded video played on a screen
    python -m ai_engine.liveness_eval             print the results

Press q or Esc on the window (or close it) to quit.
"""

import ai_engine.runtime  # noqa: F401  (thread limits: must come before numpy / cv2)

import argparse
import csv
import os
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from ai_engine.api_client import (
    ApiClient,
    ApiError,
    AttendanceEvent,
    AttendanceSender,
    EventState,
)
from ai_engine.camera import CameraError, LatestFrameReader, is_live, open_capture
from ai_engine.config import (
    DETECT_WIDTH,
    DEVICE_KEY_PATH,
    FPS_IDLE,
    FPS_LECTURE,
    GALLERY_PATH,
    IDLE_HEARTBEAT_SECONDS,
    LIVENESS_TRIALS_CSV,
    MATCH_COSINE,
    MATCH_MARGIN,
    MIN_FACE_WIDTH,
    MOTION_THRESHOLD,
    STREAM_JPEG_QUALITY,
    STREAM_MAX_FPS,
)
from ai_engine.detector import FaceDetector
from ai_engine.embedder import FaceEmbedder
from ai_engine.gallery import Gallery, GalleryWatcher, display_label
from ai_engine.liveness import LEFT, HeadTurnChallenge, head_turn_ratio
from ai_engine.lecture import Lecture, LectureFollower
from ai_engine.session_monitor import SessionMonitor, SessionView
from ai_engine.stream import FrameHub, start_server
from ai_engine.tracker import AttendanceTracker, FaceObservation, Phase, accept

EVAL_LABELS = ("genuine", "print", "screen", "video")

WINDOW = "Smart Attendance - press q or Esc to quit"
ALREADY = "already registered"
# q / Q / Esc, and the same physical Q key on an Arabic keyboard layout ('ض').
QUIT_KEYS = {ord("q"), ord("Q"), 27, ord("ض")}


def should_quit(key: int) -> bool:
    return key != -1 and (key in QUIT_KEYS or (key & 0xFF) in {ord("q"), ord("Q"), 27})


RED, GREEN, YELLOW, ORANGE, WHITE =(0, 0, 220), (0, 200, 0), (0, 210, 255), (0, 140, 255), (255, 255, 255)


def observe(frame, detector, embedder, gallery, threshold, margin,
            recognize: bool = True, stats: "LoopStats | None" = None) -> list[FaceObservation]:
    """Detect every face, but run the expensive SFace embedding (about 30 ms per face on
    one thread) only for the LARGEST face that is big enough: the tracker only ever acts
    on that one. Other faces are drawn without a name. recognize=False: detection only."""
    faces = []
    detections = detector.detect(frame)  # largest first
    if stats is not None:
        stats.detect_calls += 1
    for i, d in enumerate(detections):
        best = second = None
        if recognize and i == 0 and d.w >= MIN_FACE_WIDTH:
            best, second = gallery.top_two(embedder.embed(frame, d))
            if stats is not None:
                stats.sface_calls += 1
        ok = best is not None and accept(
            best.similarity, second.similarity if second else None, threshold, margin
        )
        faces.append(
            FaceObservation(
                d.x, d.y, d.w, d.h,
                code=best.code if ok else None,
                name=best.name if ok else None,
                similarity=best.similarity if best else 0.0,
                turn_ratio=head_turn_ratio(d.raw),
            )
        )
    return faces


def log_trial(path: Path, label: str, challenge: HeadTurnChallenge) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.is_file()
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if new:
            writer.writerow(["time_utc", "label", "result", "reason", "steps", "max_abs_ratio"])
        writer.writerow([
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            label,
            challenge.status.value,
            challenge.failure or "",
            "-".join(challenge.steps),
            f"{challenge.max_abs_ratio:.3f}",
        ])


@dataclass
class Hud:
    title: str
    subtitle: str
    view: SessionView | None = None  # None in liveness-evaluation mode
    pending: int = 0


LIGHT = (225, 225, 225)
FONT, BOLD = cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_DUPLEX
AA = cv2.LINE_AA


def make_dpi_aware() -> None:
    """Without this, Windows display scaling (125%, 150%...) stretches the OpenCV window
    as a bitmap, which makes all text blurry and faint."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor DPI aware
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


def display_width(frame_w: int, frame_h: int) -> int:
    """Largest width (at most the camera's own) whose window fits on the screen."""
    try:
        import ctypes

        screen_w = ctypes.windll.user32.GetSystemMetrics(0)
        screen_h = ctypes.windll.user32.GetSystemMetrics(1)
    except (AttributeError, OSError):
        return min(frame_w, 1280)
    fit_h = int(screen_h * 0.85) * frame_w // frame_h  # leave room for taskbar + title
    return max(640, min(frame_w, int(screen_w * 0.95), fit_h))


def _bar(frame, y0: int, y1: int, darkness: float = 0.82) -> None:
    """Dark, nearly opaque strip so the text on it stays sharp and readable."""
    roi = frame[y0:y1]
    cv2.convertScaleAbs(roi, dst=roi, alpha=1 - darkness)  # in place, no float copy


def _text(frame, text, org, font, scale, color, thick) -> None:
    cv2.putText(frame, text, org, font, scale, color, thick, AA)


def _text_right(frame, text: str, right: int, y: int, font, scale: float, color, thick: int) -> None:
    (tw, _), _ = cv2.getTextSize(text, font, scale, thick)
    _text(frame, text, (right - tw, y), font, scale, color, thick)


def _label(frame, text: str, x: int, y_bottom: int, scale: float, color, min_y: int) -> None:
    """Text on a solid colored tag (readable over any background)."""
    thick = max(1, round(scale * 2))
    (tw, th), base = cv2.getTextSize(text, BOLD, scale, thick)
    top = max(y_bottom - th - base - 8, min_y)
    cv2.rectangle(frame, (x, top), (x + tw + 10, top + th + base + 8), color, -1)
    _text(frame, text, (x + 5, top + th + 4), BOLD, scale, (0, 0, 0), thick)


def draw(frame, faces, tracker, hud: Hud, width: int | None = None):
    """Return the screen image: resized to `width`, MIRRORED, with the overlay.

    The overlay is drawn after resizing so the window never has to scale text (scaled
    text is what looks broken). Shown like a mirror, the person's own LEFT is also the
    screen's left. Recognition and liveness always run on the original frame.
    """
    s = 1.0
    if width and width != frame.shape[1]:
        s = width / frame.shape[1]
        frame = cv2.resize(frame, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    frame = cv2.flip(frame, 1)
    h, w = frame.shape[:2]
    k = w / 1280  # text and layout were designed for 1280 px wide
    head, banner_bottom, foot = int(80 * k), int(140 * k), int(44 * k)

    for f in faces:
        reason = tracker.skip_reason(f.code) if f.code and tracker.require_identity else None
        if tracker.phase in (Phase.CHALLENGE, Phase.VERIFYING):
            color = YELLOW
        elif reason == ALREADY:
            color = ORANGE
        elif reason:
            color = (170, 170, 170)  # recognized, but cannot attend this lecture
        else:
            color = GREEN if f.code else RED
        label = display_label(f.name, f.code) if f.code else "Unknown"
        fx, fy, fw, fh = (int(v * s) for v in (f.x, f.y, f.w, f.h))
        x = w - fx - fw  # box position in the mirrored picture
        cv2.rectangle(frame, (x, fy), (x + fw, fy + fh), color, max(2, int(3 * k)))
        _label(frame, f"{label}  {f.similarity:.2f}", x, fy - 2, 0.6 * k, color, banner_bottom + 4)

    # Big arrow on the side the person must turn to.
    challenge = tracker.challenge
    step = challenge.current_step if tracker.phase == Phase.CHALLENGE and challenge else None
    if step is not None and challenge.started_at is not None:
        y, a, b, t = h // 2, int(40 * k), int(240 * k), max(6, int(16 * k))
        if step == LEFT:
            cv2.arrowedLine(frame, (b, y), (a, y), YELLOW, t, AA, tipLength=0.4)
        else:
            cv2.arrowedLine(frame, (w - b, y), (w - a, y), YELLOW, t, AA, tipLength=0.4)

    # ---- header: lecture on the left, counter on the right ----
    _bar(frame, 0, head)
    _text(frame, hud.title, (int(16 * k), int(36 * k)), BOLD, 1.0 * k, WHITE, 2)
    _text(frame, f"{hud.subtitle}   |   now {datetime.now().strftime('%H:%M')}",
          (int(16 * k), int(66 * k)), FONT, 0.62 * k, LIGHT, max(1, round(1.6 * k)))
    v = hud.view
    if v is not None:
        _text_right(frame, f"{v.registered} / {v.total}", w - int(16 * k), int(46 * k),
                    BOLD, 1.45 * k, GREEN, 3)
        _text_right(frame, f"registered   present {v.present}   late {v.late}",
                    w - int(16 * k), int(70 * k), FONT, 0.55 * k, LIGHT, max(1, round(1.6 * k)))

    # ---- instruction banner ----
    if challenge is not None and challenge.status.value == "passed":
        banner_color = GREEN
    elif challenge is not None and challenge.status.value == "failed":
        banner_color = (60, 60, 255)
    elif tracker.phase in (Phase.CHALLENGE, Phase.VERIFYING):
        banner_color = YELLOW
    else:
        banner_color = WHITE
    _bar(frame, head, banner_bottom, 0.7)
    text = tracker.message
    if tracker.phase == Phase.CHALLENGE and challenge is not None and challenge.started_at is not None:
        text += f"   (step {challenge.done + 1}/{len(challenge.steps)})"
    _text(frame, text, (int(16 * k), int(122 * k)), BOLD, 1.05 * k, banner_color, 2)

    # ---- footer: last check-in and server state ----
    if v is not None:
        _bar(frame, h - foot, h)
        base_y, small = h - int(15 * k), 0.62 * k
        if v.last_label:
            last = f"Last check-in: {v.last_label}   {v.last_time}   {v.last_status}"
            _text(frame, last, (int(16 * k), base_y), FONT, small, WHITE, max(1, round(1.6 * k)))
        if v.online and not hud.pending:
            state, color = "Server OK", GREEN
        elif v.online:
            state, color = f"Sending... {hud.pending} waiting", ORANGE
        elif hud.pending:
            state, color = f"Server offline - {hud.pending} waiting", (60, 60, 255)
        else:
            state, color = "Server offline", (60, 60, 255)
        thick = max(1, round(1.6 * k))
        text_w = cv2.getTextSize(state, FONT, small, thick)[0][0]
        cv2.circle(frame, (w - int(16 * k) - text_w - int(16 * k), base_y - int(6 * k)),
                   max(4, int(7 * k)), color, -1, AA)
        _text_right(frame, state, w - int(16 * k), base_y, FONT, small, color, thick)
    return frame


def local_hhmm(iso: str) -> str:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().strftime("%H:%M")


def lecture_hud(lecture: Lecture) -> Hud:
    s = lecture.session
    when = f"{local_hhmm(s['scheduled_start'])} - {local_hhmm(s['scheduled_end'])}"
    parts = [f"Room {lecture.room}" if lecture.room else "", f"Session #{lecture.id}  {when}"]
    return Hud(s["title"], "   |   ".join(p for p in parts if p))


def idle_hud() -> Hud:
    return Hud("No lecture open", "Start a lecture from the dashboard")


# ---- idle motion gate ---------------------------------------------------------------------
def small_gray(frame) -> np.ndarray:
    """160x90 grayscale copy (about 0.5 ms), enough to see whether anything moved."""
    return cv2.cvtColor(cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)


def motion_level(previous: np.ndarray, current: np.ndarray) -> float:
    """Mean absolute grayscale change (0-255) between two small_gray() images."""
    return float(cv2.absdiff(previous, current).mean())


class MotionGate:
    """While no lecture is open: detect at FPS_IDLE only while the picture changes, else
    one heartbeat detection every `heartbeat` seconds (an empty door costs about 1 ms)."""

    def __init__(self, threshold: float = MOTION_THRESHOLD, heartbeat: float = IDLE_HEARTBEAT_SECONDS) -> None:
        self.threshold = threshold
        self.heartbeat = heartbeat
        self.reset()

    def reset(self) -> None:
        self._previous: np.ndarray | None = None
        self._last_detect = float("-inf")

    def should_detect(self, frame, now: float) -> bool:
        small = small_gray(frame)
        moved = self._previous is None or motion_level(self._previous, small) >= self.threshold
        self._previous = small
        if moved or now - self._last_detect >= self.heartbeat:
            self._last_detect = now
            return True
        return False


_UNSET = object()  # CameraApp.waiting_for before the first follow()


class CameraApp:
    """Recognize -> liveness -> send, for one lecture at a time (fixed, or followed).

    Nothing here does network I/O: the LectureFollower loads lectures in its own thread,
    the sender and the session monitor have theirs.
    """

    def __init__(self, args: argparse.Namespace, gallery: Gallery, client: ApiClient | None) -> None:
        self.args = args
        self.gallery = gallery
        self.names = gallery.students()  # code -> on-screen (English) name
        self.client = client
        self.sender = AttendanceSender(client) if client else None
        self.lecture: Lecture | None = None
        self.waiting_for = _UNSET  # session id the follower is loading while lecture is None
        self.monitor: SessionMonitor | None = None
        self.reported: set[str] = set()
        self.recorded_seen: set[str] = set()
        self.tracker = self._new_tracker()
        self.hud = Hud(f"LIVENESS EVAL: {args.eval}", "trials this run: 0") if args.eval else idle_hud()

    def _new_tracker(self) -> AttendanceTracker:
        return AttendanceTracker(skip_reason=self.skip_reason, require_identity=self.args.eval is None)

    # ---- which students may still check in -------------------------------------------
    def skip_reason(self, code: str) -> str | None:
        lec = self.lecture
        if lec is None:
            return "- no lecture is open"
        ids = lec.ids  # read once: the follower may swap in a new roster at any time
        if code not in ids:
            course = lec.course_code
            return f"is not enrolled in {course}" if course else "is not an active student"
        if ids[code] in lec.already:
            return ALREADY
        event = lec.status.get(code)
        if event is not None and event.state != EventState.REJECTED:
            return ALREADY
        return None

    # ---- switching lectures (per frame, no I/O) ---------------------------------------
    def follow(self, follower: LectureFollower) -> None:
        """Swap in whatever the follower has ready. Cheap: one lock and a few compares."""
        target, ready = follower.state()
        if ready is not None:
            if ready is not self.lecture:
                self.switch_to(ready)
            return
        target_id = target["id"] if target else None
        if self.lecture is not None or target_id != self.waiting_for:
            self.switch_to(None, target_id)

    def switch_to(self, lecture: Lecture | None, waiting_for: int | None = None) -> None:
        """Record for an already LOADED lecture, or go idle (None). waiting_for: the session
        the follower is still loading, shown on screen meanwhile."""
        if self.monitor:
            self.monitor.stop(wait=0)  # its thread may be stuck on a slow server
            self.monitor = None
        self.lecture = lecture
        self.waiting_for = waiting_for if lecture is None else _UNSET
        self.tracker = self._new_tracker()
        self.reported.clear()
        self.recorded_seen.clear()
        if lecture is None:
            if waiting_for is None:
                self.hud = idle_hud()
                self.tracker.message = "Waiting for a lecture to start"
                print(f"{now_hms()}  No open lecture - waiting")
            else:
                self.hud = Hud(f"Loading lecture #{waiting_for}", "Waiting for the server")
                self.tracker.message = "Loading the lecture..."
                print(f"{now_hms()}  Loading lecture #{waiting_for}")
            return
        self.hud = lecture_hud(lecture)
        self.monitor = SessionMonitor(self.client, lecture.id, self.names)
        self.monitor.start()  # its first refresh runs right away, in its own thread
        self.hud.view = self.monitor.view()
        print(f"{now_hms()}  Recording attendance for #{lecture.id} {lecture.session['title']}"
              + (f" in {lecture.room}" if lecture.room else ""))
        if lecture.session.get("course_id"):
            no_photos = sorted(code for code in lecture.ids if code not in self.names)
            print(f"  {len(lecture.ids)} enrolled, {len(lecture.already)} already recorded")
            if no_photos:
                print(f"  enrolled but no face photos (need RFID or enroll): {no_photos}")

    # ---- one frame -------------------------------------------------------------------
    def handle(self, faces: list[FaceObservation]) -> None:
        if self.args.eval:
            self.tracker.update(faces)
            return
        if self.lecture is None:
            return  # boxes and names are still drawn, nothing is recorded
        lec = self.lecture
        candidate = self.tracker.update(faces)
        student_id = lec.ids.get(candidate.code) if candidate is not None else None
        if candidate is not None and student_id is None:
            print(f"{now_hms()}  {candidate.code} left the roster during the check - not sent")
        elif candidate is not None:
            event = AttendanceEvent(candidate.code, student_id, lec.id,
                                    candidate.similarity, self.args.device_id)
            lec.status[candidate.code] = event
            self.reported.discard(candidate.code)
            self.recorded_seen.discard(candidate.code)
            self.sender.submit(event)
            print(f"{now_hms()}  Liveness passed: {display_label(candidate.name, candidate.code)} -> sending")
        for code, event in lec.status.items():
            if event.state == EventState.REJECTED and code not in self.reported:
                print(f"{now_hms()}  REJECTED {code}: {event.last_error}")
                self.reported.add(code)
            if event.state == EventState.RECORDED and code not in self.recorded_seen:
                self.recorded_seen.add(code)
                print(f"{now_hms()}  Recorded: {display_label(self.names.get(code), code)} ({event.result})")
                self.monitor.poke()  # update the counter right away
        self.hud.view = self.monitor.view()
        self.hud.pending = self.sender.pending_count()

    def stop(self) -> None:
        if self.monitor:
            self.monitor.stop(wait=1.0)
        if self.sender:
            self.sender.stop()
            pending = [e for e in self.sender.events() if e.state == EventState.PENDING]
            if pending:
                print(f"WARNING: {len(pending)} event(s) never reached the server and are lost: "
                      f"{[e.student_code for e in pending]}")


class LoopStats:
    """Frame-rate cap plus the numbers shown in /status (fps, ms of work per frame, CPU).

    cpu_cores comes from time.process_time (tick-based on Windows: it can read LOW; see
    docs/ROADMAP.md). Use it to compare before/after on the same machine, not to size hardware.
    """

    def __init__(self) -> None:
        self.frames, self.work_ms = 0, 0.0
        self.detect_calls = self.sface_calls = 0  # counted by observe()
        self._t0, self._cpu0 = time.perf_counter(), time.process_time()
        self._last = {"fps": 0.0, "frame_ms": 0.0, "cpu_cores": 0.0,
                      "detect_calls_per_min": 0.0, "sface_calls_per_min": 0.0}

    def pace(self, started: float, fps: float) -> None:
        work = time.perf_counter() - started
        self.frames += 1
        self.work_ms += work * 1000
        spare = 1.0 / fps - work
        if spare > 0:
            time.sleep(spare)  # nothing to do until the next frame is due
        wall = time.perf_counter() - self._t0
        if wall >= 5.0:  # refresh the published numbers every 5 seconds
            self.publish(wall)

    def publish(self, wall: float) -> None:
        """Turn the counters of the last `wall` seconds into the /status numbers."""
        cpu = time.process_time() - self._cpu0
        self._last = {"fps": round(self.frames / wall, 1),
                      "frame_ms": round(self.work_ms / max(self.frames, 1), 1),
                      "cpu_cores": round(cpu / wall, 2),
                      "detect_calls_per_min": round(self.detect_calls * 60 / wall, 1),
                      "sface_calls_per_min": round(self.sface_calls * 60 / wall, 1)}
        self.frames, self.work_ms = 0, 0.0
        self.detect_calls = self.sface_calls = 0
        self._t0, self._cpu0 = time.perf_counter(), time.process_time()

    def snapshot(self) -> dict:
        return dict(self._last)


class DisplayThread:
    """--display-fps with --serve: draws and streams EVERY camera frame (up to the camera's
    rate) in its own thread, with the latest analysis result (boxes, instructions, HUD).
    The analysis loop is never waited for, so a slow analysis frame no longer freezes the
    video. Costs only drawing + JPEG (a few ms per frame); runs only while someone watches."""

    def __init__(self, reader: "LatestFrameReader", hub: FrameHub, app: CameraApp, width: int,
                 fps: int) -> None:
        self.reader, self.hub, self.app, self.width = reader, hub, app, width
        self.gap = 1.0 / fps
        self.faces: list = []  # set by the analysis loop after each analysis
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="display", daemon=True)

    def start(self) -> "DisplayThread":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(2)

    def _run(self) -> None:
        # Frames are shown in order at an even pace (a tiny jitter buffer): the camera may
        # deliver them in pairs, and showing only the newest one halved the video rate.
        seq, next_at = 0, 0.0
        while not self._stop.is_set():
            if not self.hub.watching():
                time.sleep(0.1)
                continue
            pending = self.reader.frames_since(seq, 0.5)
            if not pending:
                continue
            if len(pending) > 2:  # fell behind: keep latency low, drop the oldest
                pending = pending[-2:]
            for seq, frame in pending:
                wait = next_at - time.perf_counter()
                if wait > 0:
                    time.sleep(wait)
                next_at = time.perf_counter() + 0.85 * self.gap  # from the START of this frame
                try:
                    picture = draw(frame, self.faces, self.app.tracker, self.app.hud, self.width)
                    ok, buffer = cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, STREAM_JPEG_QUALITY])
                except Exception as error:  # a half-updated HUD must not kill the video
                    print(f"{now_hms()}  display: {error!r}")
                    continue
                if ok:
                    self.hub.publish(buffer.tobytes(), self.hub.latest()[1])


def camera_status(app: CameraApp, follower: LectureFollower | None, stats: LoopStats,
                  frame_age: float | None, camera_frames: int = 0) -> dict:
    """What /status shows (FrameHub adds 'watchers')."""
    return {
        "session_id": app.lecture.id if app.lecture else None,
        "title": app.hud.title,
        "message": app.tracker.message,
        "phase": app.tracker.phase.value,
        "server_online": follower.online if follower else True,
        "last_frame_age": None if frame_age is None else round(frame_age, 3),
        "camera_frames": camera_frames,  # total frames from the camera (camera fps = delta / time)
        **stats.snapshot(),
    }


def device_key() -> str | None:
    """This camera's key: DEVICE_KEY in the environment, else ai_engine/data/device.key."""
    key = os.environ.get("DEVICE_KEY", "").strip()
    if not key and DEVICE_KEY_PATH.is_file():
        key = DEVICE_KEY_PATH.read_text(encoding="utf-8").strip()
    return key or None


def now_hms() -> str:
    return datetime.now().strftime("%H:%M:%S")


def main() -> int:
    parser = argparse.ArgumentParser(description="Face attendance with liveness.")
    which = parser.add_argument_group("which lecture (pick one)")
    which.add_argument("--follow", action="store_true",
                       help="record for whichever lecture is opened (from the dashboard); with --room, "
                            "only lectures in that classroom")
    which.add_argument("--session", type=int, help="an existing lecture session id (must be open)")
    which.add_argument("--course", metavar="CODE",
                       help="start a NEW session of this course now (e.g. \"CCE 311\"); needs --room")
    parser.add_argument("--room", metavar="NAME", help='classroom name, e.g. "Class 204"')
    parser.add_argument("--minutes", type=int, default=120, help="with --course: lecture length (default 120)")
    parser.add_argument("--title", help="with --course: custom title (default: course code - name)")
    parser.add_argument("--display-fps", type=int, default=0, metavar="FPS",
                        help="show the video at up to this rate (e.g. 30 for a presentation) while the "
                             f"analysis stays at {FPS_LECTURE} fps; 0 = same as the analysis (default)")
    parser.add_argument("--serve", type=int, metavar="PORT",
                        help="no window: show the camera in the browser dashboard (e.g. 8001)")
    parser.add_argument("--api", default=os.environ.get("ATTENDANCE_API", "http://127.0.0.1:8000"))
    parser.add_argument("--camera", default=os.environ.get("CAMERA_SOURCE", "0"))
    parser.add_argument("--device-id", default=os.environ.get("DEVICE_ID", "laptop-01"))
    parser.add_argument("--gallery", type=Path, default=GALLERY_PATH)
    parser.add_argument("--threshold", type=float, default=MATCH_COSINE)
    parser.add_argument("--margin", type=float, default=MATCH_MARGIN)
    parser.add_argument("--eval", choices=EVAL_LABELS, help="liveness evaluation mode (no API)")
    parser.add_argument("--trials-csv", type=Path, default=LIVENESS_TRIALS_CSV)
    args = parser.parse_args()

    chosen = [bool(args.follow), args.session is not None, args.course is not None]
    if args.eval is None and sum(chosen) != 1:
        parser.error("use one of: --follow, --session ID, or --course CODE --room NAME (or --eval LABEL)")
    if args.course and not args.room:
        parser.error('--course needs --room, e.g. --course "CCE 311" --room "Class 204"')

    try:
        detector, embedder = FaceDetector(detect_width=DETECT_WIDTH), FaceEmbedder()
        gallery = Gallery.load(args.gallery) if (args.eval is None or args.gallery.is_file()) else Gallery()
    except FileNotFoundError as error:
        print("ERROR:", error)
        return 1

    client = None if args.eval else ApiClient(args.api, token=device_key())
    app = CameraApp(args, gallery, client)
    follower = None
    if client is not None:
        # Startup only: these calls may block. Afterwards every request runs in a thread.
        try:
            if args.follow:
                room_id = client.classroom_by_name(args.room)["id"] if args.room else None
                follower = LectureFollower(client, room_id)
                follower.refresh()
                if not follower.online:
                    raise ApiError("server not reachable")
            elif args.course:
                first = client.start_session(args.course, args.room, args.minutes, args.title)
                print(f"Started session {first['id']}: {first['title']}")
                follower = LectureFollower(client, fixed=first)
            else:
                first = client.session(args.session)
                if first.get("status") != "open":
                    print(f"WARNING: session {args.session} is '{first.get('status')}', not open. "
                          "Attendance will be rejected until it is opened.")
                follower = LectureFollower(client, fixed=first)
        except ApiError as error:
            hint = (" The camera needs a device key: double-click 'Start Demo.bat', or run "
                    "scripts/manage.py create-device." if "401" in str(error) or "403" in str(error)
                    else f" Is the backend running at {args.api}?")
            print(f"ERROR: {error}.{hint}")
            return 1
        follower.step(poll=False)  # load the first lecture (on failure the thread retries)
        app.sender.start()
        app.follow(follower)
        follower.start()
        if args.follow:
            print("Following: open a lecture from the dashboard and the camera switches to it.")

    try:
        capture = open_capture(args.camera)
    except CameraError as error:
        print("ERROR:", error)
        if follower:
            follower.stop()
        app.stop()
        return 1
    reader = LatestFrameReader(capture, live=is_live(args.camera)).start()

    frame_h, frame_w = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)), int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    hub = None
    if args.serve:
        hub = FrameHub(max_fps=max(STREAM_MAX_FPS, args.display_fps))
        try:
            start_server(hub, args.serve)
        except OSError as error:
            print(f"ERROR: cannot serve on port {args.serve} ({error}). Is another camera already running?")
            reader.release()
            if follower:
                follower.stop()
            app.stop()
            return 1
        # The dashboard shows the picture at most ~900 px wide: 960 keeps it sharp while
        # drawing and JPEG cost about half of 1280 (matters at --display-fps 30).
        screen_width = min(frame_w or 1280, 960)
        print(f"Camera started. Picture at http://127.0.0.1:{args.serve}/stream (shown in the dashboard). "
              "Close this window to stop.")
    else:
        # The window shows the image 1:1 (no scaling by OpenCV or by Windows) so text is
        # sharp; the image itself is resized to fit the screen before the overlay is drawn.
        make_dpi_aware()
        cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE)
        screen_width = display_width(frame_w or 1280, frame_h or 720)
        print("Camera started. Close the window, or press q / Esc on it, to stop.")

    logged, shown, last_message = 0, 0, None
    stats, gate, faces = LoopStats(), MotionGate(), []
    last_analysis = 0.0
    display = None
    if hub is not None and args.display_fps:
        display = DisplayThread(reader, hub, app, screen_width, args.display_fps).start()
    watcher = GalleryWatcher(args.gallery, gallery) if args.gallery.is_file() else None
    try:
        while True:
            started = time.perf_counter()
            ok, frame = reader.read()  # newest frame; waits only for the camera, never the API
            if not ok:
                print("Camera stream ended or was lost.")
                break

            if watcher is not None:
                gallery, reloaded = watcher.current()  # new faces from camera enrollment
                if reloaded:
                    app.gallery, app.names = gallery, gallery.students()
                    print(f"{now_hms()}  Gallery reloaded: {len(app.names)} student(s), {len(gallery)} face(s)")

            if follower:
                app.follow(follower)  # swaps in a lecture loaded by the follower thread

            # Waiting for a lecture: detection only (boxes on screen), no SFace, low frame
            # rate, and only when something moved (or the 2 s heartbeat is due).
            recognizing = app.lecture is not None
            # --display-fps: the video can run faster than the analysis. Extra frames are only
            # drawn with the last boxes/instructions; detection, SFace and the tracker still
            # run at most FPS_LECTURE times a second.
            now = time.perf_counter()  # fine-grained (monotonic ticks in ~15.6 ms steps on Windows)
            analysis_due = True  # the loop itself is paced at FPS_LECTURE / FPS_IDLE
            if recognizing or args.eval:
                gate.reset()
                detect = analysis_due
            else:
                detect = analysis_due and gate.should_detect(frame, time.monotonic())
            if detect:
                faces = observe(frame, detector, embedder, gallery, args.threshold, args.margin,
                                recognize=recognizing, stats=stats)
                last_analysis = now
                app.handle(faces)

            if args.eval:
                for challenge in app.tracker.finished_challenges[logged:]:
                    log_trial(args.trials_csv, args.eval, challenge)
                    print(f"[{args.eval}] {challenge.status.value} {challenge.failure or ''}")
                logged = len(app.tracker.finished_challenges)
                app.hud.subtitle = f"trials this run: {logged}"

            if app.tracker.message != last_message:
                last_message = app.tracker.message
                biggest = max(faces, key=lambda f: f.w * f.h, default=None)
                extra = f"  [face sim {biggest.similarity:.2f} turn {biggest.turn_ratio:+.2f}]" if biggest else ""
                print(f"{now_hms()}  {last_message}{extra}")

            if hub is not None:
                hub.publish_raw(frame)  # reference only; encoded just for /raw.jpg (enrollment)
                status = camera_status(app, follower, stats, reader.last_frame_age, reader.grabbed)
                jpeg = None
                if display is not None:
                    display.faces = faces  # the display thread draws them on every camera frame
                elif hub.frame_due():  # nobody looking, or a frame went out < 0.1 s ago: no encode
                    picture = draw(frame, faces, app.tracker, app.hud, screen_width)
                    ok_jpg, buffer = cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, STREAM_JPEG_QUALITY])
                    jpeg = buffer.tobytes() if ok_jpg else None
                hub.publish(jpeg, status)
                # Smooth video whenever someone looks at it (dashboard, enrollment); the heavy
                # work is still gated (motion gate / no SFace while waiting), only the cheap
                # read + draw + encode run at the full rate. Nobody looking: FPS_IDLE.
                watched = hub.watching()
                busy = recognizing or args.eval or hub.raw_wanted() or watched
                rate = FPS_LECTURE if busy else FPS_IDLE
                stats.pace(started, rate)
                continue

            picture = draw(frame, faces, app.tracker, app.hud, screen_width)

            cv2.imshow(WINDOW, picture)
            stats.pace(started, max(FPS_LECTURE, args.display_fps))  # a window is always watched
            shown += 1
            if shown in (1, 2):
                # Bring the window to the front once (it may open behind the browser),
                # then let other windows go over it again.
                cv2.setWindowProperty(WINDOW, cv2.WND_PROP_TOPMOST, 1 if shown == 1 else 0)
            if should_quit(cv2.waitKey(1)):
                break
            if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                break  # closed with the window's X button
    except KeyboardInterrupt:
        pass
    finally:
        reader.release()
        if hub is None:
            cv2.destroyAllWindows()
        if display is not None:
            display.stop()
        if follower:
            follower.stop()
        app.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
