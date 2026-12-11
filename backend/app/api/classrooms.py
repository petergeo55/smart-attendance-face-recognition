from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.params import PathId, Skip
from app.core.security import ADMIN, DOCTOR, require
from app.database.session import get_db
from app.models import Classroom
from app.schemas.catalog import ClassroomCreate, ClassroomOut, ClassroomUpdate
from app.services import catalog

router = APIRouter(
    prefix="/classrooms", tags=["classrooms"], dependencies=[Depends(require(ADMIN, DOCTOR))]
)


@router.post("", response_model=ClassroomOut, status_code=201, dependencies=[Depends(require(ADMIN))])
def create_classroom(payload: ClassroomCreate, db: Session = Depends(get_db)):
    classroom = Classroom(**payload.model_dump())
    db.add(classroom)
    catalog.commit_unique(db, "CLASSROOM_NAME_EXISTS", f"Classroom '{payload.name}' already exists.")
    db.refresh(classroom)
    return classroom


@router.get("", response_model=list[ClassroomOut])
def list_classrooms(
    active_only: bool = False,
    name: str | None = Query(None, description="exact classroom name"),
    skip: Skip = 0,
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    query = select(Classroom).order_by(Classroom.name).offset(skip).limit(limit)
    if active_only:
        query = query.where(Classroom.is_active.is_(True))
    if name:
        query = query.where(Classroom.name == name.strip())
    return list(db.scalars(query))


@router.get("/{classroom_id}", response_model=ClassroomOut)
def get_classroom(classroom_id: PathId, db: Session = Depends(get_db)):
    return catalog.get_classroom_or_404(db, classroom_id)


@router.patch("/{classroom_id}", response_model=ClassroomOut, dependencies=[Depends(require(ADMIN))])
def update_classroom(classroom_id: PathId, payload: ClassroomUpdate, db: Session = Depends(get_db)):
    classroom = catalog.get_classroom_or_404(db, classroom_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(classroom, field, value)
    catalog.commit_unique(db, "CLASSROOM_NAME_EXISTS", "Another classroom already has that name.")
    db.refresh(classroom)
    return classroom
