"""按 FPS 或画面变化从影片抽出 JPEG 影格。优先用 FFmpeg，没有时改走 OpenCV。"""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path


def ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


def extract_frames(
    video_path: Path,
    dest_dir: Path,
    mode: str,
    target_fps: float,
    scene_threshold: float,
    max_frames: int,
    progress: Callable[[int, str], None] | None = None,
) -> tuple[list[Path], str]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    if mode == "fps" and ffmpeg_path():
        try:
            frames = _extract_fps_ffmpeg(video_path, dest_dir, target_fps, max_frames, progress)
            if frames:
                if progress:
                    progress(len(frames), "ffmpeg")
                return frames, "ffmpeg"
        except Exception:
            for leftover in dest_dir.glob("frame_*.jpg"):
                leftover.unlink(missing_ok=True)
    frames = _extract_opencv(video_path, dest_dir, mode, target_fps, scene_threshold, max_frames, progress)
    return frames, "opencv"


def _extract_fps_ffmpeg(
    video_path: Path,
    dest_dir: Path,
    target_fps: float,
    max_frames: int,
    progress: Callable[[int, str], None] | None = None,
) -> list[Path]:
    binary = ffmpeg_path()
    if not binary:
        raise RuntimeError("找不到 ffmpeg")
    pattern = dest_dir / "frame_%06d.jpg"
    cmd = [
        binary,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-vf",
        f"fps={target_fps}",
        "-frames:v",
        str(max_frames),
        "-q:v",
        "2",
        str(pattern),
    ]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    process = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=flags)
    while process.poll() is None:
        saved = len(list(dest_dir.glob("frame_*.jpg")))
        if progress:
            progress(saved, "ffmpeg")
        time.sleep(0.4)
    if process.returncode != 0:
        err = (process.stderr.read() if process.stderr else b"").decode("utf-8", errors="replace")[-500:]
        raise RuntimeError(err or "ffmpeg 抽帧失败")
    frames = sorted(dest_dir.glob("frame_*.jpg"))
    if progress:
        progress(len(frames), "ffmpeg")
    return frames


def _extract_opencv(
    video_path: Path,
    dest_dir: Path,
    mode: str,
    target_fps: float,
    scene_threshold: float,
    max_frames: int,
    progress: Callable[[int, str], None] | None,
) -> list[Path]:
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError("未安装 OpenCV。请在 backend 执行 pip install -r requirements.txt") from exc

    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise RuntimeError("无法打开影片。若路径或编码异常，请安装 FFmpeg 后改用 FPS 模式。")
    source_fps = float(capture.get(cv2.CAP_PROP_FPS) or 0) or 25.0
    if source_fps < 1e-3:
        source_fps = 25.0
    interval = max(1, int(round(source_fps / max(target_fps, 0.1))))
    min_gap = max(1, int(source_fps * 0.2))

    saved: list[Path] = []
    prev_small = None
    last_kept = -10**9
    index = 0
    try:
        while len(saved) < max_frames:
            ok, frame = capture.read()
            if not ok:
                break
            keep = False
            if mode == "fps":
                keep = index % interval == 0
            else:
                small = cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2GRAY)
                if prev_small is None:
                    keep = True
                else:
                    score = float(cv2.absdiff(prev_small, small).mean()) / 255.0
                    keep = score >= scene_threshold and (index - last_kept) >= min_gap
                prev_small = small
            if keep:
                path = dest_dir / f"frame_{len(saved):06d}.jpg"
                ok_enc, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
                if not ok_enc:
                    index += 1
                    continue
                path.write_bytes(buffer.tobytes())
                saved.append(path)
                last_kept = index
                if progress and (len(saved) == 1 or len(saved) % 5 == 0):
                    progress(len(saved), "opencv")
            index += 1
    finally:
        capture.release()
    if progress:
        progress(len(saved), "opencv")
    if not saved:
        raise RuntimeError("没有抽出任何影格")
    return saved
