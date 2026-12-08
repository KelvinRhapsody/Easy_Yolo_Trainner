"""路径与可调参数。资料目录可用环境变量 YOLO_DATA_DIR 覆盖。"""

from __future__ import annotations

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = BACKEND_DIR / "data"

ALLOWED_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
ALLOWED_VIDEO_EXT = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
ALLOWED_MODELS = ["yolo11n.pt", "yolo11s.pt", "yolov8n.pt", "yolov8s.pt"]
ALLOWED_DEVICES = ["auto", "cpu", "0", "1"]
ALLOWED_IMGSZ = [320, 416, 640, 960, 1280]

PALETTE = [
    "#e4572e",
    "#1f8a70",
    "#f0a202",
    "#3d5a80",
    "#7b2d8e",
    "#c44536",
    "#2a9d8f",
    "#5c4d7a",
    "#b08968",
    "#1d4e89",
    "#6a994e",
    "#9b2226",
]


def get_data_dir() -> Path:
    return Path(os.environ.get("YOLO_DATA_DIR", str(DEFAULT_DATA_DIR))).resolve()
