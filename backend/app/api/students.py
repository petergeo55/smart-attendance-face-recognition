from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.params import PathId, Skip
from app.core.errors import AppError
from app.core.security import ADMIN, DOCTOR, require
from app.database.session import get_db
from app.models import Student
from app.schemas.student import StudentCreate, StudentOut, StudentUpdate

router = APIRouter(
    prefix="/students", tags=["students"], dependencies=[Depends(require(ADMIN, DOCTOR))]
)


def _get_or_404(db: Session, student_id: int) -> Student:
    student = db.get(Student, student_id)
    if student is None:
        raise AppError("STUDENT_NOT_FOUND", f"Student {student_id} not found.", 404)
    return student


@router.post("", response_model=StudentOut, status_code=201, dependencies=[Depends(require(ADMIN))])
def create_student(payload: StudentCreate, db: Session = Depends(get_db)):
    student = Student(student_code=payload.student_code, full_name=payload.full_name)
    db.add(student)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(
            "STUDENT_CODE_EXISTS", f"student_code '{payload.student_code}' already exists.", 409
        )
    db.refresh(student)
    return student


@router.get("", response_model=list[StudentOut])
def list_students(
    active_only: bool = False,
    skip: Skip = 0,
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    query = select(Student).order_by(Student.student_code).offset(skip).limit(limit)
    if active_only:
        query = query.where(Student.is_active.is_(True))
    return list(db.scalars(query))


@router.get("/{student_id}", response_model=StudentOut)
def get_student(student_id: PathId, db: Session = Depends(get_db)):
    return _get_or_404(db, student_id)


@router.patch("/{student_id}", response_model=StudentOut, dependencies=[Depends(require(ADMIN))])
def update_student(student_id: PathId, payload: StudentUpdate, db: Session = Depends(get_db)):
    student = _get_or_404(db, student_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(student, field, value)
    db.commit()
    db.refresh(student)
    return student
