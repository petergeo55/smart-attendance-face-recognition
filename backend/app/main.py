import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse

from app.api import attendance, auth, classrooms, courses, sessions, students
from app.core.config import get_settings
from app.core.errors import register_error_handlers

logging.basicConfig(level=logging.INFO)

# The live attendance board (one static page). Served by the API itself, so the page
# and the API share one address and the browser needs no CORS setup.
DASHBOARD_FILE = Path(__file__).resolve().parents[2] / "dashboard" / "index.html"

app = FastAPI(title=get_settings().app_name, version="0.1.0")
register_error_handlers(app)

app.include_router(auth.router)
app.include_router(students.router)
app.include_router(courses.router)
app.include_router(classrooms.router)
app.include_router(sessions.router)
app.include_router(attendance.router)


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok"}


@app.get("/dashboard", include_in_schema=False)
def dashboard():
    """Live board: http://127.0.0.1:8000/dashboard (add ?session=ID for a specific lecture)."""
    # no-cache: the browser always checks for a newer page (a fix must show after a refresh)
    return FileResponse(DASHBOARD_FILE, media_type="text/html", headers={"Cache-Control": "no-cache"})


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/dashboard")
