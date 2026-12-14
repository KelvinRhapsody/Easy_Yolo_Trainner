"""按 FPS 或画面变化从影片抽出 JPEG 影格。优先用 FFmpeg，没有时改走 OpenCV。"""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

_stops: set[str] = set()
_processes: dict[str, subprocess.Popen] = {}
_guard = threading.Lock()

STALL_SECONDS = 40
READ_TIMEOUT_SECONDS = 12
MAX_SECONDS = 20 * 60


def request_video_stop(job_id: str) -> None:
    with _guard:
        _stops.add(job_id)
        process = _processes.get(job_id)
    if process is not None and process.poll() is None:
        process.kill()


def _stopped(job_id: str | None) -> bool:
    if not job_id:
        return False
    with _guard:
        return job_id in _stops


def _clear_stop(job_id: str | None) -> None:
    if not job_id:
        return
    with _guard:
        _stops.discard(job_id)
        _processes.pop(job_id, None)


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
    job_id: str | None = None,
) -> tuple[list[Path], str, str]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    warning = ""
    try:
        if mode == "fps" and ffmpeg_path():
            try:
                frames, warning = _extract_fps_ffmpeg(
                    video_path, dest_dir, target_fps, max_frames, progress, job_id
                )
                if frames:
                    return frames, "ffmpeg", warning
            except Exception as exc:
                warning = str(exc)
                for leftover in dest_dir.glob("frame_*.jpg"):
                    leftover.unlink(missing_ok=True)
                if _stopped(job_id):
                    raise
        frames, opencv_warning = _extract_opencv(
            video_path, dest_dir, mode, target_fps, scene_threshold, max_frames, progress, job_id
        )
        return frames, "opencv", opencv_warning or warning
    finally:
        _clear_stop(job_id)


def _extract_fps_ffmpeg(
    video_path: Path,
    dest_dir: Path,
    target_fps: float,
    max_frames: int,
    progress: Callable[[int, str], None] | None = None,
    job_id: str | None = None,
) -> tuple[list[Path], str]:
    binary = ffmpeg_path()
    if not binary:
        raise RuntimeError("找不到 ffmpeg")
    pattern = dest_dir / "frame_%06d.jpg"
    cmd = [
        binary,
        "-nostdin",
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
    process = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=flags)
    if job_id:
        with _guard:
            _processes[job_id] = process
    started = time.monotonic()
    last_count = -1
    last_change = started
    warning = ""
    try:
        while process.poll() is None:
            if _stopped(job_id):
                process.kill()
                raise RuntimeError("已停止切帧")
            saved = len(list(dest_dir.glob("frame_*.jpg")))
            now = time.monotonic()
            if saved != last_count:
                last_count = saved
                last_change = now
                if progress:
                    progress(saved, "ffmpeg")
            if now - last_change > STALL_SECONDS:
                process.kill()
                warning = "读取超时，已停止。若已有图片，会保留已切出的部分。"
                break
            if now - started > MAX_SECONDS:
                process.kill()
                warning = "切帧超过 20 分钟，已停止。已切出的图片会保留。"
                break
            time.sleep(0.4)
    finally:
        if process.poll() is None:
            process.kill()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
    if process.returncode not in (0, None) and not warning and not _stopped(job_id):
        err = (process.stderr.read() if process.stderr else b"").decode("utf-8", errors="replace")[-500:]
        frames = sorted(dest_dir.glob("frame_*.jpg"))
        if not frames:
            raise RuntimeError(err or "ffmpeg 抽帧失败")
        warning = err or "ffmpeg 中途失败，已保留已切出的图片"
    frames = sorted(dest_dir.glob("frame_*.jpg"))
    if progress:
        progress(len(frames), "ffmpeg")
    if not frames:
        raise RuntimeError(warning or "ffmpeg 没有抽出任何影格")
    return frames, warning


def _extract_opencv(
    video_path: Path,
    dest_dir: Path,
    mode: str,
    target_fps: float,
    scene_threshold: float,
    max_frames: int,
    progress: Callable[[int, str], None] | None,
    job_id: str | None = None,
) -> tuple[list[Path], str]:
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError("未安装 OpenCV。请在 backend 执行 pip install -r requirements.txt") from exc

    opened = _call_with_timeout(lambda: cv2.VideoCapture(str(video_path)), READ_TIMEOUT_SECONDS)
    capture = opened
    if capture is None or not capture.isOpened():
        raise RuntimeError("无法打开影片，或打开超时。请换编码，或安装 FFmpeg 后用 FPS 模式。")
    source_fps = float(capture.get(cv2.CAP_PROP_FPS) or 0) or 25.0
    if source_fps < 1e-3:
        source_fps = 25.0
    interval = max(1, int(round(source_fps / max(target_fps, 0.1))))
    min_gap = max(1, int(source_fps * 0.2))

    saved: list[Path] = []
    prev_small = None
    last_kept = -10**9
    index = 0
    warning = ""
    started = time.monotonic()
    try:
        while len(saved) < max_frames:
            if _stopped(job_id):
                raise RuntimeError("已停止切帧")
            if time.monotonic() - started > MAX_SECONDS:
                warning = "切帧超过 20 分钟，已停止。已切出的图片会保留。"
                break
            try:
                ok, frame = _call_with_timeout(lambda: capture.read(), READ_TIMEOUT_SECONDS)
            except TimeoutError:
                warning = "读取影格超时，已停止。已切出的图片会保留。"
                break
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
        raise RuntimeError(warning or "没有抽出任何影格")
    return saved, warning


def _call_with_timeout(fn, timeout: float):
    box: dict = {}

    def run() -> None:
        try:
            box["value"] = fn()
        except Exception as exc:
            box["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise TimeoutError("读取影片超时")
    if "error" in box:
        raise box["error"]
    return box.get("value")
