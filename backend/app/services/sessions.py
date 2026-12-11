from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.timeutils import utcnow
from app.models import LectureSession, SessionStatus


def get_session_or_404(db: Session, session_id: int) -> LectureSession:
    session = db.get(LectureSession, session_id)
    if session is None:
        raise AppError("SESSION_NOT_FOUND", f"Session {session_id} not found.", 404)
    return session


def open_session(db: Session, session_id: int, now: datetime | None = None) -> LectureSession:
    session = get_session_or_404(db, session_id)
    if session.status != SessionStatus.SCHEDULED:
        raise AppError(
            "INVALID_SESSION_STATE",
            f"Only a scheduled session can be opened (current: {session.status.value}).",
            409,
        )
    if session.classroom_id is not None:
        busy = db.scalar(select(LectureSession).where(
            LectureSession.classroom_id == session.classroom_id,
            LectureSession.status == SessionStatus.OPEN,
            LectureSession.id != session.id,
        ))
        if busy is not None:
            raise AppError("ROOM_BUSY", f"Lecture #{busy.id} '{busy.title}' is still open in this "
                           "classroom. Close it first.", 409)
    session.status = SessionStatus.OPEN
    session.opened_at = now or utcnow()
    try:
        db.commit()  # the partial unique index is the final guard against two at once
    except IntegrityError:
        db.rollback()
        raise AppError("ROOM_BUSY", "Another lecture was just opened in this classroom.", 409)
    db.refresh(session)
    return session


def close_session(db: Session, session_id: int, now: datetime | None = None) -> LectureSession:
    session = get_session_or_404(db, session_id)
    if session.status != SessionStatus.OPEN:
        raise AppError(
            "INVALID_SESSION_STATE",
            f"Only an open session can be closed (current: {session.status.value}).",
            409,
        )
    session.status = SessionStatus.CLOSED
    session.closed_at = now or utcnow()
    db.commit()
    db.refresh(session)
    return session
