"""Shared path/query parameter types (range-checked before they reach the database)."""

from typing import Annotated

from fastapi import Path, Query

from app.schemas.common import MAX_ID, MAX_SKIP

PathId = Annotated[int, Path(ge=1, le=MAX_ID)]
QueryId = Annotated[int | None, Query(ge=1, le=MAX_ID)]
Skip = Annotated[int, Query(ge=0, le=MAX_SKIP)]
