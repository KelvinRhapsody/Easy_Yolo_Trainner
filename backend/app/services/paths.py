from __future__ import annotations

from pathlib import Path

from app.config import get_data_dir


def dataset_root(dataset_id: str) -> Path:
    return get_data_dir() / "datasets" / dataset_id


def raw_dir(dataset_id: str) -> Path:
    return dataset_root(dataset_id) / "raw"


def image_file(dataset_id: str, image_id: str, ext: str, location: str = "raw") -> Path:
    suffix = ext if ext.startswith(".") else f".{ext}"
    base = dataset_root(dataset_id) / ("archive" if location == "archive" else "raw")
    return base / f"{image_id}{suffix}"


def stored_image_path(image) -> Path:
    return image_file(image.dataset_id, image.id, image.file_ext, getattr(image, "location", None) or "raw")


def video_file(video_id: str, ext: str) -> Path:
    suffix = ext if ext.startswith(".") else f".{ext}"
    return get_data_dir() / "uploads" / f"{video_id}{suffix}"


def yolo_root(dataset_id: str) -> Path:
    return dataset_root(dataset_id) / "yolo"


def run_dir(dataset_id: str, run_id: str) -> Path:
    return get_data_dir() / "runs" / dataset_id / run_id


def export_dir(run_id: str) -> Path:
    return get_data_dir() / "exports" / run_id
