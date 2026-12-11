"""Live face recognition demo: shows each face with its Name (ID).

From the project root:

    python -m ai_engine.demo                         laptop camera
    python -m ai_engine.demo --camera 1              another camera (DroidCam client, USB camera)
    python -m ai_engine.demo --camera http://PHONE_IP:4747/video     DroidCam over Wi-Fi
    python -m ai_engine.demo --image photo.jpg --out result.jpg      test on one photo

Press q or Esc in the window to quit.
"""

import argparse
import os
import sys
import time
from pathlib import Path

import cv2

from ai_engine.camera import CameraError, open_capture
from ai_engine.config import GALLERY_PATH, MATCH_COSINE
from ai_engine.detector import FaceDetector
from ai_engine.embedder import FaceEmbedder
from ai_engine.enroll import load_image
from ai_engine.gallery import Gallery
from ai_engine.pipeline import FaceRecognitionPipeline, draw_results


def run_image(pipeline: FaceRecognitionPipeline, image_path: Path, out_path: Path | None) -> int:
    frame = load_image(image_path)
    if frame is None:
        print(f"ERROR: could not read image {image_path}")
        return 1
    results = pipeline.process(frame)
    if not results:
        print("No face found.")
    for r in results:
        who = f"{r.best.name} ({r.best.code})" if r.accepted else "Unknown"
        score = f"{r.best.similarity:.3f}" if r.best else "-"
        print(f"face at ({r.detection.x},{r.detection.y}) -> {who}  similarity={score}")
    if out_path:
        cv2.imencode(out_path.suffix or ".jpg", draw_results(frame, results))[1].tofile(str(out_path))
        print(f"Saved {out_path}")
    return 0


def run_camera(pipeline: FaceRecognitionPipeline, args: argparse.Namespace) -> int:
    try:
        capture = open_capture(args.camera)
    except CameraError as error:
        print("ERROR:", error)
        return 1

    writer = None
    frames, started, last_print = 0, time.perf_counter(), time.perf_counter()
    fps = 0.0
    try:
        while args.max_frames is None or frames < args.max_frames:
            ok, frame = capture.read()
            if not ok:
                print("Camera stream ended or was lost.")
                break

            t0 = time.perf_counter()
            results = pipeline.process(frame)
            latency_ms = (time.perf_counter() - t0) * 1000
            frames += 1
            fps = frames / (time.perf_counter() - started)

            if not args.headless:
                draw_results(frame, results)
                cv2.putText(frame, f"FPS {fps:.1f}  latency {latency_ms:.0f} ms", (10, 25),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
                cv2.imshow("Smart Attendance - press q to quit", frame)
                if cv2.waitKey(1) & 0xFF in (27, ord("q")):
                    break
            if args.save_video:
                if writer is None:
                    h, w = frame.shape[:2]
                    writer = cv2.VideoWriter(args.save_video, cv2.VideoWriter_fourcc(*"mp4v"), 20, (w, h))
                writer.write(draw_results(frame, results) if args.headless else frame)

            if args.headless and time.perf_counter() - last_print >= 1.0:
                last_print = time.perf_counter()
                names = [f"{r.best.name} ({r.best.code})" if r.accepted else "Unknown" for r in results]
                print(f"frame {frames}  fps={fps:.1f}  latency={latency_ms:.0f}ms  faces={names}")
    finally:
        capture.release()
        if writer is not None:
            writer.release()
        if not args.headless:
            cv2.destroyAllWindows()

    print(f"Processed {frames} frame(s), average {fps:.1f} FPS.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Live face recognition demo.")
    parser.add_argument("--camera", default=os.environ.get("CAMERA_SOURCE", "0"),
                        help="camera number, DroidCam URL, or video file (default: 0)")
    parser.add_argument("--gallery", type=Path, default=GALLERY_PATH)
    parser.add_argument("--threshold", type=float, default=MATCH_COSINE,
                        help=f"cosine similarity to accept a match (default {MATCH_COSINE})")
    parser.add_argument("--image", type=Path, help="recognize faces in one photo instead of the camera")
    parser.add_argument("--out", type=Path, help="with --image: save the annotated photo here")
    parser.add_argument("--headless", action="store_true", help="no window; print results")
    parser.add_argument("--max-frames", type=int, help="stop after N frames")
    parser.add_argument("--save-video", help="save the annotated video to this .mp4 file")
    args = parser.parse_args()

    try:
        pipeline = FaceRecognitionPipeline(
            FaceDetector(), FaceEmbedder(), Gallery.load(args.gallery), args.threshold
        )
    except FileNotFoundError as error:
        print("ERROR:", error)
        return 1
    if args.image:
        return run_image(pipeline, args.image, args.out)
    return run_camera(pipeline, args)


if __name__ == "__main__":
    sys.exit(main())
