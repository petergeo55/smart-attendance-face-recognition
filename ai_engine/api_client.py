"""Talks to the backend API. Standard library only (urllib), no extra dependency.

Every attendance event gets its own event_id ONCE and keeps it for all retries, so the
backend's idempotency makes retrying safe: a retry of an event that already reached the
server returns the original record instead of creating a new one.

The retry queue here lives in memory only. If the program is closed while events are
still pending they are lost; the persistent SQLite outbox is Milestone 6 (Offline Mode).
"""

import inspect
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum


class ApiError(RuntimeError):
    pass


@dataclass
class Response:
    status: int  # HTTP status, or 0 when the server could not be reached
    body: dict
    headers: dict = field(default_factory=dict)  # response headers (ETag), lower-case keys

    @property
    def error_code(self) -> str | None:
        error = self.body.get("error") if isinstance(self.body, dict) else None
        return error.get("code") if isinstance(error, dict) else None


# send(method, url, payload[, headers]) -> Response. The headers argument is optional so
# simple test fakes with three parameters keep working (they just never get If-None-Match).
Transport = Callable[..., Response]


def _lower(headers) -> dict:
    return {k.lower(): v for k, v in headers.items()} if headers else {}


def urllib_transport(timeout: float = 5.0) -> Transport:
    def send(method: str, url: str, payload: dict | None, headers: dict | None = None) -> Response:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            url, data=data, method=method,
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as reply:
                return Response(reply.status, _json(reply.read()), _lower(reply.headers))
        except urllib.error.HTTPError as error:  # urllib raises for 304 as well
            return Response(error.code, _json(error.read()), _lower(error.headers))
        except (urllib.error.URLError, OSError) as error:
            return Response(0, {"error": {"code": "UNREACHABLE", "message": str(error)}})

    return send


def _json(raw: bytes) -> dict:
    try:
        value = json.loads(raw.decode("utf-8") or "{}")
        return value if isinstance(value, dict) else {"data": value}
    except ValueError:
        return {}


def _takes_headers(send: Transport) -> bool:
    """True if the transport accepts a 4th (headers) argument."""
    try:
        params = list(inspect.signature(send).parameters.values())
    except (TypeError, ValueError):
        return False
    if any(p.name == "headers" or p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in params):
        return True
    return sum(p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) for p in params) >= 4


class ApiClient:
    """Shared by several threads (sender, follower, monitor); the ETag cache is locked."""

    def __init__(self, base_url: str, transport: Transport | None = None, token: str | None = None) -> None:
        """token: the device key (dev_...) or a user token, sent as Authorization: Bearer."""
        self.base_url = base_url.rstrip("/")
        raw = transport or urllib_transport()
        self._send_headers = _takes_headers(raw)
        if token and self._send_headers:
            auth = {"Authorization": f"Bearer {token}"}

            def send(method, url, payload, headers=None):
                return raw(method, url, payload, {**(headers or {}), **auth})

            self.send = send
        else:
            self.send = raw
        self._etags: dict[str, tuple[str, object]] = {}  # path -> (ETag, last body)
        self._lock = threading.Lock()

    def get_if_changed(self, path: str) -> tuple[object, bool]:
        """GET with If-None-Match. Returns (data, changed); a 304 gives the cached body and
        changed=False. Only paths whose answer carried an ETag are cached."""
        with self._lock:
            cached = self._etags.get(path)
        if cached and self._send_headers:
            response = self.send("GET", self.base_url + path, None, {"If-None-Match": cached[0]})
        else:
            response = self.send("GET", self.base_url + path, None)
        if response.status == 304 and cached:
            return cached[1], False
        if response.status != 200:
            error = response.body.get("error") if isinstance(response.body, dict) else None
            message = error.get("message", "") if isinstance(error, dict) else ""
            raise ApiError(f"GET {path} failed (HTTP {response.status}) {message}".strip())
        data = response.body.get("data", response.body)
        etag = _lower(response.headers).get("etag")
        if etag:
            with self._lock:
                self._etags[path] = (etag, data)
        return data, True

    def _get(self, path: str):
        return self.get_if_changed(path)[0]

    def student_ids_by_code(self) -> dict[str, int]:
        """student_code -> database id, for active students. Pages through all of them."""
        result: dict[str, int] = {}
        skip = 0
        while True:
            page = self._get(f"/students?active_only=true&skip={skip}&limit=500")
            result.update({s["student_code"]: s["id"] for s in page})
            if len(page) < 500:
                return result
            skip += 500

    def _post(self, path: str, payload: dict | None = None) -> dict:
        response = self.send("POST", self.base_url + path, payload)
        if response.status not in (200, 201):
            message = response.body.get("error", {}).get("message", "") if response.body else ""
            raise ApiError(f"POST {path} failed (HTTP {response.status}) {message}".strip())
        return response.body

    def summary(self, session_id: int) -> dict:
        return self._get(f"/sessions/{session_id}/summary")

    def counts(self, session_id: int) -> dict:
        """Cheap aggregate: present / late / absent / total and the last check-in."""
        return self._get(f"/sessions/{session_id}/counts")

    def roster(self, session_id: int) -> tuple[dict[str, int], bool]:
        """Students expected in this lecture: (student_code -> id, changed since last call)."""
        rows, changed = self.get_if_changed(f"/sessions/{session_id}/roster")
        return {r["student_code"]: r["id"] for r in rows}, changed

    def course_by_code(self, code: str) -> dict:
        found = self._get(f"/courses?code={urllib.parse.quote(code.strip())}")
        if not found:
            raise ApiError(f"Course '{code}' not found. Add it with POST /courses or import_catalog.py")
        return found[0]

    def classroom_by_name(self, name: str) -> dict:
        found = self._get(f"/classrooms?name={urllib.parse.quote(name.strip())}")
        if not found:
            raise ApiError(f"Classroom '{name}' not found. Add it with POST /classrooms or import_catalog.py")
        return found[0]

    def enrolled_student_ids(self, course_id: int) -> set[int]:
        return {s["id"] for s in self._get(f"/courses/{course_id}/students")}

    def start_session(self, course_code: str, classroom_name: str, minutes: int,
                      title: str | None = None) -> dict:
        """Create a session of this course in this room, starting now, open it, return it."""
        course = self.course_by_code(course_code)
        room = self.classroom_by_name(classroom_name)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        body = {
            "course_id": course["id"],
            "classroom_id": room["id"],
            "scheduled_start": now.isoformat(),
            "scheduled_end": (now + timedelta(minutes=minutes)).isoformat(),
        }
        if title:
            body["title"] = title
        session = self._post("/sessions", body)
        return self._post(f"/sessions/{session['id']}/open")

    def recorded_student_ids(self, session_id: int) -> set[int]:
        """Students that already have an attendance record in this session."""
        result: set[int] = set()
        skip = 0
        while True:
            page = self._get(f"/attendance?session_id={session_id}&skip={skip}&limit=500")
            result.update(r["student_id"] for r in page)
            if len(page) < 500:
                return result
            skip += 500

    def session(self, session_id: int) -> dict:
        return self._get(f"/sessions/{session_id}")

    def post_attendance(self, payload: dict) -> Response:
        return self.send("POST", self.base_url + "/attendance", payload)


class EventState(str, Enum):
    PENDING = "pending"  # not confirmed by the server yet (will retry)
    RECORDED = "recorded"  # 201 created or 200 already recorded
    REJECTED = "rejected"  # the server refused it (4xx); retrying will not help


# 4xx answers are final: the request itself is wrong (closed session, inactive student...).
# 408 / 429 and every 5xx or network error are temporary, so the event is retried.
RETRYABLE_4XX = {408, 429}


@dataclass
class AttendanceEvent:
    student_code: str
    student_id: int
    session_id: int
    similarity: float
    device_id: str
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    occurred_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    state: EventState = EventState.PENDING
    attempts: int = 0
    last_error: str | None = None
    result: str | None = None  # "created" / "already_recorded"

    def payload(self) -> dict:
        return {
            "student_id": self.student_id,
            "session_id": self.session_id,
            "method": "face",
            "occurred_at": self.occurred_at,  # capture time, not send time
            "event_id": self.event_id,
            "device_id": self.device_id,
            "verification_score": round(self.similarity, 4),
            "liveness_passed": True,
        }


class AttendanceSender:
    """Sends events in a background thread and keeps retrying the temporary failures."""

    def __init__(self, client: ApiClient, retry_seconds: float = 3.0) -> None:
        self.client = client
        self.retry_seconds = retry_seconds
        self._events: list[AttendanceEvent] = []
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def submit(self, event: AttendanceEvent) -> None:
        with self._lock:
            self._events.append(event)
        self._wake.set()

    def events(self) -> list[AttendanceEvent]:
        with self._lock:
            return list(self._events)

    def pending_count(self) -> int:
        return sum(1 for e in self.events() if e.state == EventState.PENDING)

    def send_once(self, event: AttendanceEvent) -> None:
        """One delivery attempt. Updates the event's state in place."""
        event.attempts += 1
        response = self.client.post_attendance(event.payload())
        if response.status in (200, 201):
            event.state = EventState.RECORDED
            event.result = response.body.get("result")
            event.last_error = None
        elif 400 <= response.status < 500 and response.status not in RETRYABLE_4XX:
            event.state = EventState.REJECTED
            event.last_error = response.error_code or f"HTTP {response.status}"
        else:
            event.last_error = response.error_code or f"HTTP {response.status}"

    def flush(self) -> None:
        """Try every pending event once (called by the worker; handy in tests)."""
        for event in self.events():
            if event.state == EventState.PENDING:
                self.send_once(event)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="attendance-sender", daemon=True)
        self._thread.start()

    def stop(self, wait: float = 3.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(wait)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.flush()
            self._wake.wait(self.retry_seconds if self.pending_count() else None)
            self._wake.clear()
            if self.pending_count() and not self._stop.is_set():
                time.sleep(0.05)
