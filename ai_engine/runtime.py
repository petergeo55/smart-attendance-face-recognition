"""Process-wide CPU limits. Import this FIRST in every entry point (before numpy / cv2).

Measured on the team laptop (docs/ROADMAP.md): with OpenCV's default thread pool every
YuNet call burned about 4x the CPU for a small speed-up (57 ms CPU on 1 thread vs 217 ms
CPU on 16 threads), and the idle demo camera used about 5 cores. A small fixed thread
count keeps the classroom device cool and leaves cores for the outbox, RFID and kiosk.

    AI_THREADS=1    threads for OpenCV and numpy (default 1)

AI_THREADS=1 runs every OpenCV call in the thread that makes it (cv2.setNumThreads(0)).
With a shared pool (2 threads) the camera grabber's colour conversion and the display
thread's drawing had to wait for the face model to free the pool, so camera frames came
in bursts and the dashboard video stalled at ~16 fps (measured 2026-11-15). One thread is
also the most CPU-efficient setting measured in docs/ROADMAP.md.
"""

import os

THREADS = max(1, int(os.environ.get("AI_THREADS", "1")))

# Must be set before numpy / OpenBLAS is imported anywhere in the process.
for var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(var, str(THREADS))

import cv2  # noqa: E402

cv2.setNumThreads(0 if THREADS == 1 else THREADS)  # 0 = no pool: run in the calling thread
