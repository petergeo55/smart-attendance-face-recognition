from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

StudentCode = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class StudentCreate(BaseModel):
    student_code: StudentCode
    full_name: FullName


class StudentUpdate(BaseModel):
    full_name: FullName | None = None
    is_active: bool | None = None


class StudentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    student_code: str
    full_name: str
    is_active: bool
    created_at: datetime
