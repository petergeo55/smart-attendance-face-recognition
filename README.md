# Smart University Attendance

Offline face-recognition attendance for university classrooms. A student looks at the classroom camera, the system recognises the face, checks that a real person is there (not a photo), and records **present** or **late** for the lecture open in that room. The doctor watches it update live on a dashboard.

Runs on an ordinary PC: **no internet, no GPU, no cloud.**

![Liveness check: the system asks for a head turn in a random direction](docs/screenshots/1_head_turn.jpg)

## How it works

1. **Detect + recognise:** OpenCV YuNet finds the face; SFace turns it into an embedding and matches it against the enrolled students.
2. **Liveness:** the student is asked to turn their head in a *random* direction, then look straight. A printed photo or a phone screen cannot follow a random instruction.
3. **Record:** the camera program sends the event to the FastAPI server, which applies the rules (enrolled in the course, one open lecture per room, present vs late, each event counted once even if resent).
4. **Dashboard:** a one-page live view of who is in the room, arrivals, and attendance %, with CSV export.

![Live dashboard](docs/screenshots/3_dashboard.jpg)

## Results (measured on a Ryzen 7 7735HS laptop, Nov 2026)

| | |
|---|---|
| Face analysis | 15 times per second (recognition + liveness) |
| Live video | 30 fps (was 10: fixed by switching the Windows camera backend from DirectShow to Media Foundation) |
| Idle CPU between lectures | ~5 cores before rework, 0.05 core after (~100x less) |
| Time at the camera | 3 to 6 s per student (~133 students per camera in the first 10 minutes) |
| Recognition test | 31 photos of 5 people, every photo matched its owner, zero false accepts (threshold 0.42, set in the gap between 0.37 and 0.51). Small sample; a formal FAR/FRR test is planned. |
| Automated tests | 265 (150 server, 15 of them security; 115 camera program) |
| Cost of one classroom kit | about 19,968 EGP (mini PC + webcam + screen) |

## Security

- Passwords hashed with argon2id; admin and doctor roles.
- Each classroom camera has its own key and cannot record attendance for another room.
- Face attendance is rejected unless liveness passed.
- Student photos, face data, real student lists and `.env` are git-ignored and never committed.

## Stack

Python, OpenCV (YuNet, SFace), FastAPI, SQLAlchemy + Alembic, PostgreSQL (SQLite for development), pytest, plain HTML/JS dashboard.

## Project layout

```
ai_engine/    camera program: detection, recognition, liveness, tracking, enrollment
backend/      FastAPI server: API, rules, auth, database models, migrations, tests
dashboard/    live attendance dashboard (single page)
scripts/      setup, CSV import, admin tools, one-click demo
docs/         roadmap, development log (Arabic), screenshots
```

## Run it (Windows)

```powershell
py -m venv .venv
.venv\Scripts\pip install -r backend\requirements.txt -r ai_engine\requirements.txt
copy backend\.env.example backend\.env
.venv\Scripts\python scripts\download_models.py      # YuNet + SFace from OpenCV Zoo (~37 MB)
cd backend; ..\.venv\Scripts\alembic upgrade head; cd ..
```

Then:

- `Create Admin.bat`: create the first dashboard account.
- `scripts\import_students.py` / `import_catalog.py`: load students, courses and rooms from CSV (see the `*.sample.csv` files).
- `Enroll Student.bat`: capture a student's face from the camera.
- `Start Demo.bat`: starts the server, camera program and dashboard with one double-click.

Tests:

```powershell
cd backend; ..\.venv\Scripts\python -m pytest -q; cd ..
.venv\Scripts\python -m pytest -q ai_engine
```

## Author

Peter George Gerges, AI Engineering student, East Port Said National University.
