"""One click for the presentation: database -> server -> camera -> dashboard (one screen).

Double-click "Start Demo.bat" in the project folder (or run: python scripts/demo.py).
Then, in the dashboard: choose the course and the classroom and press "Start lecture".
The camera picture is inside the dashboard and it records for the lecture you started.

    python scripts/demo.py          start everything
    python scripts/demo.py --stop   close open lectures, stop the camera and the server

Settings (camera source, ports) are in scripts/demo_settings.json.
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
SETTINGS_FILE = ROOT / "scripts" / "demo_settings.json"
STATE_FILE = ROOT / ".demo_state.json"
DEFAULTS = {"camera": "0", "api": "http://127.0.0.1:8000", "camera_port": 8001, "room": "",
            "display_fps": 0}

sys.path.insert(0, str(ROOT))
from ai_engine.config import DETECTOR_MODEL, GALLERY_PATH, RECOGNIZER_MODEL  # noqa: E402

NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)


def step(n: int, text: str) -> None:
    print(f"\n[{n}/5] {text}")


def fail(message: str) -> int:
    print(f"\n  PROBLEM: {message}")
    return 1


def load_settings() -> dict:
    settings = dict(DEFAULTS)
    if SETTINGS_FILE.is_file():
        settings.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
    return settings


def http_ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as reply:
            return reply.status == 200
    except OSError:
        return False


def wait_for(url: str, seconds: float) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if http_ok(url):
            return True
        time.sleep(0.5)
    return False


def run_quiet(args: list[str], cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def start_window(title: str, args: list[str], cwd: Path, minimized: bool = True) -> subprocess.Popen:
    """Start a program in its own titled console window. The window stays open after the
    program ends (cmd /k), so an error message can still be read there."""
    if os.name != "nt":
        return subprocess.Popen(args, cwd=cwd)
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = 7 if minimized else 1  # SW_SHOWMINNOACTIVE / SW_SHOWNORMAL
    command = f"title {title}&& {subprocess.list2cmdline(args)}"
    return subprocess.Popen(["cmd.exe", "/k", command], cwd=cwd, creationflags=NEW_CONSOLE, startupinfo=info)


def device_key_works(api: str) -> bool:
    """True if ai_engine/data/device.key is accepted by the server (POST /devices/heartbeat)."""
    key_file = ROOT / "ai_engine" / "data" / "device.key"
    if not key_file.is_file():
        return False
    request = urllib.request.Request(api + "/devices/heartbeat", method="POST",
                                     headers={"Authorization": "Bearer " + key_file.read_text(encoding="utf-8").strip()})
    try:
        with urllib.request.urlopen(request, timeout=5) as reply:
            return reply.status == 200
    except OSError:
        return False


def kill_tree(pid: int | None) -> None:
    if pid:
        run_quiet(["taskkill", "/PID", str(pid), "/T", "/F"])


def port_owner(port: int) -> int | None:
    """Process listening on this local port (Windows), or None."""
    result = run_quiet(["netstat", "-ano", "-p", "TCP"])
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[3] == "LISTENING" and parts[1].endswith(f":{port}"):
            return int(parts[4])
    return None


def start(_: argparse.Namespace) -> int:
    s = load_settings()
    api, cam_port = s["api"].rstrip("/"), int(s["camera_port"])
    camera_url = f"http://127.0.0.1:{cam_port}"
    print("Smart University Attendance - demo")

    step(1, "Database")
    result = run_quiet([str(PYTHON), "-m", "alembic", "upgrade", "head"], BACKEND)
    if result.returncode != 0:
        last = (result.stderr or result.stdout).strip().splitlines()[-1:] or ["?"]
        return fail("cannot reach PostgreSQL or update the tables.\n  "
                    f"{last[0]}\n  Is the 'postgresql-x64-17' service running? (services.msc)")
    print("  OK: PostgreSQL reachable, tables up to date")

    step(2, "Face models and gallery")
    for path, fix in ((DETECTOR_MODEL, "python scripts/download_models.py"),
                      (RECOGNIZER_MODEL, "python scripts/download_models.py"),
                      (GALLERY_PATH, "python -m ai_engine.enroll")):
        if not Path(path).is_file():
            return fail(f"missing {path}\n  Fix: {fix}")
    print("  OK")

    step(3, "API server")
    server_pid = None
    if http_ok(api + "/health"):
        if STATE_FILE.is_file():  # started by an earlier Start Demo: Stop Demo should still stop it
            server_pid = json.loads(STATE_FILE.read_text(encoding="utf-8")).get("server_pid")
        print(f"  OK: already running at {api}")
    else:
        port = api.rsplit(":", 1)[-1]
        server_pid = start_window("Attendance Server", [str(PYTHON), "-m", "uvicorn", "app.main:app",
                                                        "--host", "127.0.0.1", "--port", port], BACKEND).pid
        if not wait_for(api + "/health", 20):
            return fail("the server did not start. Open the 'Attendance Server' window to see why.")
        print(f"  OK: started at {api} (minimized window 'Attendance Server')")

    step(4, "Camera")
    # The camera logs in with a device key bound to one classroom; make one if missing/invalid.
    if not device_key_works(api):
        manage = [str(PYTHON), str(ROOT / "scripts" / "manage.py"), "create-device", "--replace"]
        if s.get("room"):
            manage += ["--room", s["room"]]
        made = run_quiet(manage, ROOT)
        if made.returncode != 0:
            detail = (made.stdout + made.stderr).strip()[-300:]
            return fail(f"could not create the camera's device key: {detail}")
        print("  " + made.stdout.strip().splitlines()[-1])
    old = port_owner(cam_port)
    if old:
        kill_tree(old)
        print("  closed the camera that was already running")
        time.sleep(1.0)  # let Windows release the webcam
    command = [str(PYTHON), "-u", "-m", "ai_engine.attend", "--follow", "--serve", str(cam_port),
               "--api", api, "--camera", str(s["camera"])]
    if int(s.get("display_fps") or 0):  # presentation: smoother video, same analysis rate
        command += ["--display-fps", str(int(s["display_fps"]))]
    camera_pid = start_window("Attendance Camera", command, ROOT).pid
    if not wait_for(camera_url + "/status", 30):
        return fail("the camera did not start. Open the 'Attendance Camera' window to see why "
                    "(another program using the webcam? wrong camera number in demo_settings.json?)")
    print(f"  OK: camera running, waiting for a lecture (minimized window 'Attendance Camera')")

    step(5, "Dashboard")
    webbrowser.open(api + "/dashboard")
    print(f"  OK: {api}/dashboard")
    if run_quiet([str(PYTHON), str(ROOT / "scripts" / "manage.py"), "has-admin"], ROOT).returncode != 0:
        print("  NOTE: no admin account yet. Double-click 'Create Admin.bat' once, then log in.")

    STATE_FILE.write_text(json.dumps({"server_pid": server_pid, "camera_pid": camera_pid, "api": api,
                                      "camera_port": cam_port}), encoding="utf-8")
    print("\nReady. In the dashboard: choose the course and the classroom, then press 'Start lecture'.")
    print("To finish: double-click 'Stop Demo.bat'.")
    return 0


def stop(_: argparse.Namespace) -> int:
    state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.is_file() else {}
    s = load_settings()
    api = state.get("api", s["api"]).rstrip("/")

    closed = run_quiet([str(PYTHON), str(ROOT / "scripts" / "manage.py"), "close-open-lectures"], ROOT)
    print((closed.stdout or closed.stderr).strip() or "Lectures: could not close")

    camera = state.get("camera_pid") or port_owner(int(state.get("camera_port", s["camera_port"])))
    kill_tree(camera)
    print("Camera: stopped" if camera else "Camera: not running")

    if state.get("server_pid"):
        kill_tree(state["server_pid"])
        print("Server: stopped")
    else:
        print("Server: left running (it was not started by Start Demo)")
    STATE_FILE.unlink(missing_ok=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Start or stop the whole demo with one command.")
    parser.add_argument("--stop", action="store_true", help="close open lectures, camera and server")
    args = parser.parse_args()
    return stop(args) if args.stop else start(args)


if __name__ == "__main__":
    sys.exit(main())
