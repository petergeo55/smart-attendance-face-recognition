from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.params import PathId, Skip
from app.core.etag import etag_json
from app.core.security import ADMIN, DOCTOR, require
from app.database.session import get_db
from app.models import Course
from app.schemas.catalog import CourseCreate, CourseOut, CourseUpdate, EnrollRequest, EnrollResult
from app.schemas.student import StudentOut
from app.services import catalog

router = APIRouter(prefix="/courses", tags=["courses"], dependencies=[Depends(require(ADMIN, DOCTOR))])


@router.post("", response_model=CourseOut, status_code=201, dependencies=[Depends(require(ADMIN))])
def create_course(payload: CourseCreate, db: Session = Depends(get_db)):
    course = Course(code=payload.code, name=payload.name)
    db.add(course)
    catalog.commit_unique(db, "COURSE_CODE_EXISTS", f"Course code '{payload.code}' already exists.")
    db.refresh(course)
    return course


@router.get("", response_model=list[CourseOut])
def list_courses(
    active_only: bool = False,
    code: str | None = Query(None, description="exact course code, e.g. CS101"),
    skip: Skip = 0,
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    query = select(Course).order_by(Course.code).offset(skip).limit(limit)
    if active_only:
        query = query.where(Course.is_active.is_(True))
    if code:
        query = query.where(Course.code == code.strip().upper())
    return list(db.scalars(query))


@router.get("/{course_id}", response_model=CourseOut)
def get_course(course_id: PathId, db: Session = Depends(get_db)):
    return catalog.get_course_or_404(db, course_id)


@router.patch("/{course_id}", response_model=CourseOut, dependencies=[Depends(require(ADMIN))])
def update_course(course_id: PathId, payload: CourseUpdate, db: Session = Depends(get_db)):
    course = catalog.get_course_or_404(db, course_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(course, field, value)
    db.commit()
    db.refresh(course)
    return course


@router.get("/{course_id}/students", response_model=list[StudentOut])
def list_enrolled_students(
    course_id: PathId, request: Request, active_only: bool = False, db: Session = Depends(get_db)
):
    """Answers with a weak ETag; send it back as If-None-Match to get a 304."""
    catalog.get_course_or_404(db, course_id)
    return etag_json(request, catalog.enrolled_students(db, course_id, active_only), list[StudentOut])


@router.post("/{course_id}/students", response_model=EnrollResult, dependencies=[Depends(require(ADMIN))])
def enroll_students(course_id: PathId, payload: EnrollRequest, db: Session = Depends(get_db)):
    """Enroll students by student_code. Repeating it is safe (already enrolled = skipped)."""
    course = catalog.get_course_or_404(db, course_id)
    return catalog.enroll_by_codes(db, course, payload.student_codes)


@router.delete("/{course_id}/students/{student_id}", status_code=204, dependencies=[Depends(require(ADMIN))])
def unenroll_student(course_id: PathId, student_id: PathId, db: Session = Depends(get_db)):
    """Remove a student from the course. Past attendance records are kept."""
    catalog.unenroll(db, catalog.get_course_or_404(db, course_id), student_id)
    return Response(status_code=204)
