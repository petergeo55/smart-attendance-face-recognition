"""Which lecture the camera is recording attendance for, and everything it needs about it.

Follow mode: the camera always records for the most recently OPENED lecture that is still
open (optionally only in its own classroom). Opening a lecture from the dashboard is all it
takes to switch the camera; closing it makes the camera wait.

All network I/O happens in the LectureFollower's background thread: it picks the lecture,
loads it (with backoff when the server fails) and refreshes its roster. The camera loop
only reads state() and swaps in the ready Lecture object, so a slow or hanging server can
never freeze the picture.
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from ai_engine.api_client import ApiClient, ApiError, AttendanceEvent


@dataclass(eq=False)  # compared by identity: the camera loop checks "is this the same object"
class Lecture:
    session: dict
    ids: dict[str, int]  # student_code -> database id, students expected in this lecture
    enrolled: set[int] | None  # roster ids (+ already recorded); None only when built by hand
    already: set[int]  # recorded before the camera picked this lecture up
    status: dict[str, AttendanceEvent] = field(default_factory=dict)  # sent by this camera

    @property
    def id(self) -> int:
        return self.session["id"]

    @property
    def course_code(self) -> str:
        return (self.session.get("course") or {}).get("code", "")

    @property
    def room(self) -> str | None:
        return (self.session.get("classroom") or {}).get("name")

    def set_roster(self, ids: dict[str, int]) -> None:
        # Plain assignments: the camera thread reads lec.ids once per lookup.
        self.ids = ids
        self.enrolled = set(ids.values()) | self.already


def load_lecture(client: ApiClient, session: dict) -> Lecture:
    """Fetch everything the camera needs for this session (raises ApiError). Blocking:
    call it from the follower thread (or once at startup), never from the frame loop."""
    ids, _ = client.roster(session["id"])
    already = client.recorded_student_ids(session["id"])
    lecture = Lecture(session=session, ids={}, enrolled=None, already=already)
    lecture.set_roster(ids)
    return lecture


def pick_latest_open(sessions: list[dict], classroom_id: int | None = None) -> dict | None:
    """The open session opened most recently (in this classroom, if given)."""
    candidates = [
        s for s in sessions
        if s.get("status") == "open" and (classroom_id is None or s.get("classroom_id") == classroom_id)
    ]
    return max(candidates, key=lambda s: s.get("opened_at") or "", default=None)


def _log(message: str) -> None:
    print(f"{datetime.now().strftime('%H:%M:%S')}  {message}")


class LectureFollower:
    """Background thread: which lecture to record for, and its loaded Lecture.

    Follow mode polls GET /sessions every `interval` seconds. Fixed mode (fixed=session,
    for --session / --course) never polls, it only loads that one lecture.
    state(), ready() and current() never touch the network.
    """

    MIN_RETRY, MAX_RETRY = 2.0, 60.0

    def __init__(self, client: ApiClient, classroom_id: int | None = None, interval: float = 2.0,
                 fixed: dict | None = None, roster_every: float = 60.0,
                 clock: Callable[[], float] = time.monotonic,
                 log: Callable[[str], None] = _log) -> None:
        self.client = client
        self.classroom_id = classroom_id
        self.interval = interval
        self.fixed = fixed
        self.roster_every = roster_every
        self.clock = clock
        self.log = log
        self.online = False
        self.failed_id: int | None = None  # lecture that failed to load (retry with backoff)
        self.retry_at = 0.0
        self.retry_delay = self.MIN_RETRY
        self._target: dict | None = fixed
        self._ready: Lecture | None = None
        self._roster_at = 0.0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ---- read by the camera loop (no I/O) ---------------------------------------------
    def current(self) -> dict | None:
        """The session the camera should record for (may still be loading)."""
        with self._lock:
            return self._target

    def ready(self) -> Lecture | None:
        with self._lock:
            return self._ready

    def state(self) -> tuple[dict | None, Lecture | None]:
        """(target session, its loaded Lecture or None while loading), read together."""
        with self._lock:
            return self._target, self._ready

    # ---- network side (follower thread, or once at startup) ---------------------------
    def refresh(self) -> dict | None:
        """Poll the server for the lecture to follow (follow mode only)."""
        if self.fixed is not None:
            return self.fixed
        try:
            query = "/sessions?status=open&limit=100"
            if self.classroom_id is not None:
                query += f"&classroom_id={self.classroom_id}"
            chosen = pick_latest_open(self.client._get(query), self.classroom_id)
            self.online = True
        except ApiError:
            self.online = False  # keep following the last lecture while the server is away
            return self.current()
        with self._lock:
            self._target = chosen
            if self._ready is not None and (chosen is None or chosen["id"] != self._ready.id):
                self._ready = None  # old lecture closed or replaced: stop recording for it
        return chosen

    def step(self, poll: bool = True) -> None:
        """One round: poll (follow mode), load the target if needed, refresh the roster."""
        if poll:
            self.refresh()
        target, ready = self.state()
        now = self.clock()
        if target is None:
            return
        if ready is None:
            self._load(target, now)
        elif now - self._roster_at >= self.roster_every:
            self._refresh_roster(ready, now)

    def _load(self, target: dict, now: float) -> None:
        if target["id"] == self.failed_id and now < self.retry_at:
            return  # backing off
        try:
            lecture = load_lecture(self.client, target)
        except ApiError as error:
            # Back off (2 s, 4 s, ... 60 s) instead of hammering a failing server.
            same = self.failed_id == target["id"]
            self.retry_delay = min(self.retry_delay * 2, self.MAX_RETRY) if same else self.MIN_RETRY
            self.failed_id, self.retry_at = target["id"], now + self.retry_delay
            self.online = False
            self.log(f"Could not load lecture #{target['id']}: {error} (retry in {self.retry_delay:.0f} s)")
            return
        self.failed_id, self.retry_delay = None, self.MIN_RETRY
        self.online = True
        with self._lock:
            if self._target is not None and self._target["id"] == lecture.id:
                self._ready = lecture
                self._roster_at = now

    def _refresh_roster(self, lecture: Lecture, now: float) -> None:
        """Pick up students enrolled or (de)activated while the lecture is running.
        An unchanged roster is a 304 with an empty body."""
        self._roster_at = now
        try:
            ids, changed = self.client.roster(lecture.id)
        except ApiError:
            self.online = False
            return  # server away: keep the current list
        self.online = True
        if changed and ids != lecture.ids:
            self.log(f"Roster changed: {len(lecture.ids)} -> {len(ids)} students")
            lecture.set_roster(ids)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="lecture-follower", daemon=True)
        self._thread.start()

    def stop(self, wait: float = 3.0) -> None:
        self._stop.set()
        if self._thread is not None and wait:
            self._thread.join(wait)

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.step(poll=self.fixed is None)
            except Exception as error:  # one bad answer must not kill the follower
                self.log(f"Lecture follower error: {error!r}")
