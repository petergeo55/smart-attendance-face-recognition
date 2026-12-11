"""Courses, classrooms and enrollments."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.student import StudentCode

CourseCode = Annotated[
    str, StringConstraints(strip_whitespace=True, to_upper=True, min_length=1, max_length=32)
]
Name200 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Name100 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class CourseCreate(BaseModel):
    code: CourseCode
    name: Name200


class CourseUpdate(BaseModel):
    name: Name200 | None = None
    is_active: bool | None = None


class CourseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    is_active: bool
    created_at: datetime


class CourseBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str


class ClassroomCreate(BaseModel):
    name: Name100
    building: Name100 | None = None
    capacity: int | None = Field(default=None, ge=1, le=5000)


class ClassroomUpdate(BaseModel):
    name: Name100 | None = None
    building: Name100 | None = None
    capacity: int | None = Field(default=None, ge=1, le=5000)
    is_active: bool | None = None


class ClassroomOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    building: str | None
    capacity: int | None
    is_active: bool
    created_at: datetime


class ClassroomBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class EnrollRequest(BaseModel):
    student_codes: list[StudentCode] = Field(min_length=1, max_length=2000)


class EnrollResult(BaseModel):
    added: list[str]
    already_enrolled: list[str]
    not_found: list[str]
