import logging
import math

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError

logger = logging.getLogger("errors")


class AppError(Exception):
    """A business-rule error that maps to a clear JSON response."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _json_safe(value):
    """NaN/inf are not valid JSON: show them as text (e.g. the rejected input "nan")."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    return value


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Same body as FastAPI's default 422, but a rejected NaN no longer turns it into a 500.
        return JSONResponse(status_code=422, content={"detail": _json_safe(jsonable_encoder(exc.errors()))})

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(DataError)
    async def handle_data_error(_: Request, exc: DataError) -> JSONResponse:
        # The database rejected a value (out of range, too long, ...): the client's fault,
        # not a 500. The SQL itself stays in the log, never in the response.
        logger.warning("DataError: %s", exc.orig)
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "INVALID_INPUT", "message": "A value is out of range or malformed."}},
        )
