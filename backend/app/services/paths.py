from __future__ import annotations

from pathlib import Path

from app.config import get_data_dir


def dataset_root(dataset_id: str) -> Path:
    return get_data_dir() / "datasets" / dataset_id


def raw_dir(dataset_id: str) -> Path:
    return dataset_root(dataset_id) / "raw"


def image_file(dataset_id: str, image_id: str, ext: str) -> Path:
    suffix = ext if ext.startswith(".") else f".{ext}"
    return raw_dir(dataset_id) / f"{image_id}{suffix}"


def video_file(video_id: str, ext: str) -> Path:
    suffix = ext if ext.startswith(".") else f".{ext}"
    return get_data_dir() / "uploads" / f"{video_id}{suffix}"


def yolo_root(dataset_id: str) -> Path:
    return dataset_root(dataset_id) / "yolo"


def run_dir(dataset_id: str, run_id: str) -> Path:
    return get_data_dir() / "runs" / dataset_id / run_id


def export_dir(run_id: str) -> Path:
    return get_data_dir() / "exports" / run_id
