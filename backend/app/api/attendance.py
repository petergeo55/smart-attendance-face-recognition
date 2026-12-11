from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.params import QueryId, Skip
from app.core.errors import AppError
from app.core.security import ADMIN, DEVICE, DOCTOR, Actor, require
from app.database.session import get_db
from app.models import AttendanceRecord, LectureSession
from app.schemas.attendance import AttendanceCreate, AttendanceOut, AttendanceResult
from app.services.attendance import register_attendance

router = APIRouter(
    prefix="/attendance", tags=["attendance"], dependencies=[Depends(require(ADMIN, DOCTOR, DEVICE))]
)


@router.post("", response_model=AttendanceResult, status_code=201)
def create_attendance(payload: AttendanceCreate, response: Response, db: Session = Depends(get_db),
                      actor: Actor = Depends(require(ADMIN, DEVICE))):
    """201 = new record created. 200 = already recorded (duplicate or event replay).
    A device may only record for lectures in its own classroom, and its device_id comes
    from its key (whatever the body says)."""
    data = payload.model_dump()
    if actor.is_device:
        session = db.get(LectureSession, payload.session_id)
        if session is not None and session.classroom_id != actor.classroom_id:
            raise AppError("FORBIDDEN", "This device belongs to another classroom.", 403)
        data["device_id"] = actor.name
    outcome = register_attendance(db, **data)
    if not outcome.created:
        response.status_code = 200
    return AttendanceResult(
        result="created" if outcome.created else "already_recorded",
        record=AttendanceOut.model_validate(outcome.record),
    )


@router.get("", response_model=list[AttendanceOut])
def list_attendance(
    session_id: QueryId = None,
    student_id: QueryId = None,
    skip: Skip = 0,
    limit: int = Query(100, ge=1, le=500),
    actor: Actor = Depends(require(ADMIN, DOCTOR, DEVICE)),
    db: Session = Depends(get_db),
):
    if actor.is_device:  # a camera: only the records of a lecture in its own classroom
        session = db.get(LectureSession, session_id) if session_id is not None else None
        if session is None or session.classroom_id != actor.classroom_id:
            raise AppError("FORBIDDEN", "A device must ask for a lecture of its own classroom.", 403)
    query = select(AttendanceRecord).order_by(AttendanceRecord.occurred_at.desc())
    if session_id is not None:
        query = query.where(AttendanceRecord.session_id == session_id)
    if student_id is not None:
        query = query.where(AttendanceRecord.student_id == student_id)
    return list(db.scalars(query.offset(skip).limit(limit)))
