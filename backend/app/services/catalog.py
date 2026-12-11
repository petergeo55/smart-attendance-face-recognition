"""Courses, classrooms and enrollments."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Classroom, Course, Enrollment, Student


def get_course_or_404(db: Session, course_id: int) -> Course:
    course = db.get(Course, course_id)
    if course is None:
        raise AppError("COURSE_NOT_FOUND", f"Course {course_id} not found.", 404)
    return course


def get_classroom_or_404(db: Session, classroom_id: int) -> Classroom:
    classroom = db.get(Classroom, classroom_id)
    if classroom is None:
        raise AppError("CLASSROOM_NOT_FOUND", f"Classroom {classroom_id} not found.", 404)
    return classroom


def commit_unique(db: Session, code: str, message: str) -> None:
    """Commit, turning a unique-constraint violation into a clear 409."""
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(code, message, 409)


def is_enrolled(db: Session, student_id: int, course_id: int) -> bool:
    return db.scalar(
        select(Enrollment.id).where(
            Enrollment.student_id == student_id, Enrollment.course_id == course_id
        )
    ) is not None


def enroll_by_codes(db: Session, course: Course, student_codes: list[str]) -> dict[str, list[str]]:
    """Enroll students given their student_code. Safe to repeat (already enrolled = skipped)."""
    codes = list(dict.fromkeys(student_codes))  # unique, keep order
    students = {s.student_code: s for s in db.scalars(select(Student).where(Student.student_code.in_(codes)))}
    enrolled_ids = set(
        db.scalars(select(Enrollment.student_id).where(Enrollment.course_id == course.id))
    )
    result: dict[str, list[str]] = {"added": [], "already_enrolled": [], "not_found": []}
    for code in codes:
        student = students.get(code)
        if student is None:
            result["not_found"].append(code)
        elif student.id in enrolled_ids:
            result["already_enrolled"].append(code)
        else:
            db.add(Enrollment(student_id=student.id, course_id=course.id))
            enrolled_ids.add(student.id)
            result["added"].append(code)
    commit_unique(db, "ENROLLMENT_CONFLICT", "Enrollment changed at the same time; try again.")
    return result


def unenroll(db: Session, course: Course, student_id: int) -> None:
    enrollment = db.scalar(
        select(Enrollment).where(Enrollment.course_id == course.id, Enrollment.student_id == student_id)
    )
    if enrollment is None:
        raise AppError("NOT_ENROLLED", f"Student {student_id} is not enrolled in {course.code}.", 404)
    db.delete(enrollment)
    db.commit()


def enrolled_students(db: Session, course_id: int, active_only: bool = False) -> list[Student]:
    query = (
        select(Student)
        .join(Enrollment, Enrollment.student_id == Student.id)
        .where(Enrollment.course_id == course_id)
        .order_by(Student.student_code)
    )
    if active_only:
        query = query.where(Student.is_active.is_(True))
    return list(db.scalars(query))
