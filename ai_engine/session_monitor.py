"""Keeps the camera screen's session numbers fresh: GET /sessions/{id}/counts every few
seconds in a background thread (a cheap aggregate; with If-None-Match an unchanged answer
is a 304). The server is the source of truth, so the counts also include students
registered by another device or by RFID.
"""

import threading
from dataclasses import dataclass
from datetime import datetime

from ai_engine.api_client import ApiClient, ApiError
from ai_engine.gallery import display_label


@dataclass(frozen=True)
class SessionView:
    online: bool = False  # last refresh reached the server
    total: int = 0  # present + late + absent (attendees no longer expected still count)
    present: int = 0
    late: int = 0
    last_label: str | None = None  # most recent check-in, e.g. "Sample Student (20260002)"
    last_time: str | None = None  # local HH:MM
    last_status: str | None = None  # present / late

    @property
    def registered(self) -> int:
        return self.present + self.late


def view_from_counts(counts: dict, names: dict[str, str]) -> SessionView:
    """counts: GET /sessions/{id}/counts. names: student_code -> on-screen name (English),
    used instead of the DB full_name."""
    present, late = counts.get("present", 0), counts.get("late", 0)
    total = counts.get("total", present + late + counts.get("absent", 0))
    label = time = status = None
    last = counts.get("last")
    if last:
        label = display_label(names.get(last["student_code"]), last["student_code"])
        when = datetime.fromisoformat(last["occurred_at"].replace("Z", "+00:00"))
        time = when.astimezone().strftime("%H:%M")
        status = last.get("status")
    return SessionView(
        online=True,
        total=total,
        present=present,
        late=late,
        last_label=label,
        last_time=time,
        last_status=status,
    )


class SessionMonitor:
    def __init__(self, client: ApiClient, session_id: int, names: dict[str, str],
                 interval: float = 3.0) -> None:
        self.client = client
        self.session_id = session_id
        self.names = names
        self.interval = interval
        self._view = SessionView()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def view(self) -> SessionView:
        with self._lock:
            return self._view

    def refresh(self) -> SessionView:
        try:
            view = view_from_counts(self.client.counts(self.session_id), self.names)
        except ApiError:
            old = self.view()  # keep the last known numbers, just mark offline
            view = SessionView(False, old.total, old.present, old.late,
                               old.last_label, old.last_time, old.last_status)
        with self._lock:
            self._view = view
        return view

    def poke(self) -> None:
        """Refresh now (e.g. right after a check-in) instead of waiting for the timer."""
        self._wake.set()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="session-monitor", daemon=True)
        self._thread.start()

    def stop(self, wait: float = 3.0) -> None:
        """wait=0 from the camera loop: the daemon thread may be stuck in a slow request,
        it ends by itself once that returns."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None and wait:
            self._thread.join(wait)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.refresh()
            if self._stop.is_set():
                return
            self._wake.wait(self.interval)
            self._wake.clear()
