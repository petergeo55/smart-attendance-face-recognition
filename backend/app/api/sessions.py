from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.params import PathId, QueryId, Skip
from app.core.errors import AppError
from app.core.etag import etag_json
from app.core.security import ADMIN, DEVICE, DOCTOR, Actor, require
from app.database.session import get_db
from app.models import LectureSession, SessionStatus
from app.schemas.attendance import RosterEntry, SessionCounts, SessionSummary
from app.schemas.session import SessionCreate, SessionOut
from app.services import attendance as attendance_service
from app.services import catalog
from app.services import sessions as session_service

router = APIRouter(
    prefix="/sessions", tags=["sessions"], dependencies=[Depends(require(ADMIN, DOCTOR, DEVICE))]
)
PEOPLE = Depends(require(ADMIN, DOCTOR))  # create / open / close: never a device


def _visible(db: Session, session_id: int, actor: Actor) -> LectureSession:
    """The session, if this caller may see it: a device only sees its own classroom."""
    session = session_service.get_session_or_404(db, session_id)
    if actor.is_device and session.classroom_id != actor.classroom_id:
        raise AppError("FORBIDDEN", "This device belongs to another classroom.", 403)
    return session

# GET endpoints below answer with a weak ETag; send it back as If-None-Match to get a 304.


@router.post("", response_model=SessionOut, status_code=201, dependencies=[PEOPLE])
def create_session(payload: SessionCreate, db: Session = Depends(get_db)):
    """A lecture of one course in one classroom. Title defaults to "<code> - <name>"."""
    course = catalog.get_course_or_404(db, payload.course_id)
    classroom = catalog.get_classroom_or_404(db, payload.classroom_id)
    if not course.is_active:
        raise AppError("COURSE_INACTIVE", f"Course {course.code} is deactivated.", 409)
    if not classroom.is_active:
        raise AppError("CLASSROOM_INACTIVE", f"Classroom '{classroom.name}' is deactivated.", 409)
    session = LectureSession(
        title=payload.title or f"{course.code} - {course.name}",
        course_id=course.id,
        classroom_id=classroom.id,
        scheduled_start=payload.scheduled_start,
        scheduled_end=payload.scheduled_end,
        late_after_minutes=payload.late_after_minutes,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


@router.get("", response_model=list[SessionOut])
def list_sessions(
    request: Request,
    course_id: QueryId = None,
    classroom_id: QueryId = None,
    status: SessionStatus | None = None,
    skip: Skip = 0,
    limit: int = Query(100, ge=1, le=500),
    actor: Actor = Depends(require(ADMIN, DOCTOR, DEVICE)),
    db: Session = Depends(get_db),
):
    if actor.is_device:
        classroom_id = actor.classroom_id  # a camera only ever sees its own classroom
    # Course and classroom in one extra query each, instead of two per session.
    query = (
        select(LectureSession)
        .options(selectinload(LectureSession.course), selectinload(LectureSession.classroom))
        .order_by(LectureSession.scheduled_start.desc())
    )
    if course_id is not None:
        query = query.where(LectureSession.course_id == course_id)
    if classroom_id is not None:
        query = query.where(LectureSession.classroom_id == classroom_id)
    if status is not None:
        query = query.where(LectureSession.status == status)
    sessions = list(db.scalars(query.offset(skip).limit(limit)))
    return etag_json(request, sessions, list[SessionOut])


@router.get("/{session_id}", response_model=SessionOut)
def get_session(session_id: PathId, request: Request, db: Session = Depends(get_db),
                actor: Actor = Depends(require(ADMIN, DOCTOR, DEVICE))):
    return etag_json(request, _visible(db, session_id, actor), SessionOut)


@router.post("/{session_id}/open", response_model=SessionOut, dependencies=[PEOPLE])
def open_session(session_id: PathId, db: Session = Depends(get_db)):
    return session_service.open_session(db, session_id)


@router.post("/{session_id}/close", response_model=SessionOut, dependencies=[PEOPLE])
def close_session(session_id: PathId, db: Session = Depends(get_db)):
    return session_service.close_session(db, session_id)


@router.get("/{session_id}/summary", response_model=SessionSummary, dependencies=[PEOPLE])
def session_summary(session_id: PathId, request: Request, db: Session = Depends(get_db)):
    return etag_json(request, attendance_service.session_summary(db, session_id), SessionSummary)


@router.get("/{session_id}/counts", response_model=SessionCounts)
def session_counts(session_id: PathId, request: Request, db: Session = Depends(get_db),
                   actor: Actor = Depends(require(ADMIN, DOCTOR, DEVICE))):
    _visible(db, session_id, actor)
    """Present/late/absent numbers and the last scan: cheap enough to poll."""
    return etag_json(request, attendance_service.session_counts(db, session_id), SessionCounts)


@router.get("/{session_id}/roster", response_model=list[RosterEntry])
def session_roster(session_id: PathId, request: Request, db: Session = Depends(get_db),
                   actor: Actor = Depends(require(ADMIN, DOCTOR, DEVICE))):
    _visible(db, session_id, actor)
    """Students expected in this lecture (enrolled + active), ordered by student_code."""
    return etag_json(request, attendance_service.session_roster(db, session_id), list[RosterEntry])
