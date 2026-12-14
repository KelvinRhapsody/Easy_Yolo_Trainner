from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class DatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    val_ratio: float = Field(default=0.2, ge=0.05, le=0.5)


class DatasetOut(BaseModel):
    id: str
    name: str
    description: str
    val_ratio: float
    created_at: str
    class_count: int
    image_count: int
    confirmed_count: int
    prelabeled_count: int


class ClassCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    color: str | None = None


class ClassPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    color: str | None = None


class ClassOut(BaseModel):
    id: int
    dataset_id: str
    name: str
    color: str
    yolo_index: int


class ImageOut(BaseModel):
    id: str
    dataset_id: str
    width: int
    height: int
    split: str
    status: str
    source: str
    video_id: str | None
    frame_index: int | None
    original_name: str
    folder_id: str | None
    box_count: int
    created_at: str
    file_url: str


class ImageListOut(BaseModel):
    items: list[ImageOut]
    total: int


class UploadImagesOut(BaseModel):
    items: list[ImageOut]
    errors: list[str]


class ImageStatusIn(BaseModel):
    status: Literal["confirmed", "unlabeled", "prelabeled"]


class BoxIn(BaseModel):
    class_id: int
    x_center: float
    y_center: float
    width: float
    height: float
    shape: Literal["rect", "polygon", "circle", "line", "point"] = "rect"
    points: list[list[float]] = Field(default_factory=list)
    source: Literal["manual", "ai"] = "manual"
    confidence: float | None = None


class AnnotationPut(BaseModel):
    boxes: list[BoxIn]
    confirm: bool = True


class AnnotationOut(BaseModel):
    id: int
    image_id: str
    class_id: int
    x_center: float
    y_center: float
    width: float
    height: float
    shape: str = "rect"
    points: list[list[float]] = Field(default_factory=list)
    source: str
    confidence: float | None


class VideoCreateQuery(BaseModel):
    mode: Literal["fps", "scene"] = "fps"
    fps: float = Field(default=1.0, gt=0, le=30)
    scene_threshold: float = Field(default=0.18, ge=0.01, le=0.95)
    max_frames: int = Field(default=300, ge=1, le=5000)


class VideoUploadOut(BaseModel):
    items: list[VideoOut]
    errors: list[str]


class VideoStartIn(BaseModel):
    video_ids: list[str] = Field(min_length=1)
    mode: Literal["fps", "scene"] = "fps"
    fps: float = Field(default=1.0, gt=0, le=30)
    scene_threshold: float = Field(default=0.18, ge=0.01, le=0.95)
    max_frames: int = Field(default=300, ge=1, le=5000)


class VideoOut(BaseModel):
    id: str
    dataset_id: str
    filename: str
    status: str
    mode: str
    fps: float
    scene_threshold: float
    max_frames: int
    decoder: str
    extracted: int
    error: str
    created_at: str
    finished_at: str | None


class MaterializeOut(BaseModel):
    root: str
    yaml_path: str
    train_count: int
    val_count: int
    class_names: list[str]


class TrainCreate(BaseModel):
    base_model: str = "yolo11n.pt"
    epochs: int = Field(default=30, ge=1, le=500)
    imgsz: int = 640
    batch: int = Field(default=8, ge=1, le=64)
    device: str = "auto"
    patience: int = Field(default=20, ge=0, le=200)
    folder_id: str = ""
    folder_ids: list[str] = Field(default_factory=list)


class TrainRunOut(BaseModel):
    id: str
    dataset_id: str
    version: int
    status: str
    base_model: str
    epochs: int
    imgsz: int
    batch: int
    device: str
    patience: int
    current_epoch: int
    best_map50: float | None
    metrics: dict
    log: str
    class_names: list[str]
    weights_ready: bool
    onnx_ready: bool
    folder_id: str = ""
    folder_ids: list[str] = Field(default_factory=list)
    error: str
    created_at: str
    started_at: str | None
    finished_at: str | None


class PrelabelCreate(BaseModel):
    run_id: str
    confidence: float = Field(default=0.25, ge=0.01, le=0.99)
    image_ids: list[str] | None = None
    folder_id: str = ""
    folder_ids: list[str] = Field(default_factory=list)
    overwrite_manual: bool = False


class PrelabelOut(BaseModel):
    id: str
    dataset_id: str
    run_id: str
    status: str
    confidence: float
    total: int
    done: int
    labeled: int
    error: str
    created_at: str
    finished_at: str | None


class FolderOut(BaseModel):
    id: str
    dataset_id: str
    name: str
    video_id: str | None
    archived: bool
    archived_at: str | None
    image_count: int
    confirmed_count: int
    created_at: str


class FolderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class ArchiveOut(BaseModel):
    archive_folder_id: str
    image_count: int
    bytes_freed: int
    folder_name: str
    detail: str


class ArchiveLogOut(BaseModel):
    id: str
    dataset_id: str
    action: str
    folder_name: str
    archive_folder_id: str
    image_count: int
    bytes_freed: int
    detail: str
    created_at: str


class CleanupOut(BaseModel):
    bytes_freed: int
    path: str


class HotkeyPut(BaseModel):
    bindings: dict[str, str]
