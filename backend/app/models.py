from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.utils import utcnow


class Base(DeclarativeBase):
    pass


class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    val_ratio: Mapped[float] = mapped_column(Float, default=0.2)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LabelClass(Base):
    __tablename__ = "label_classes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_id: Mapped[str] = mapped_column(String(16), ForeignKey("datasets.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    color: Mapped[str] = mapped_column(String(16))
    yolo_index: Mapped[int] = mapped_column(Integer)


class ImageFolder(Base):
    __tablename__ = "folders"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(String(16), ForeignKey("datasets.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    video_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    archived: Mapped[bool] = mapped_column(default=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ImageItem(Base):
    __tablename__ = "images"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(String(16), ForeignKey("datasets.id"), index=True)
    folder_id: Mapped[str | None] = mapped_column(String(16), ForeignKey("folders.id"), nullable=True, index=True)
    location: Mapped[str] = mapped_column(String(16), default="raw")
    file_ext: Mapped[str] = mapped_column(String(8))
    original_name: Mapped[str] = mapped_column(String(255), default="")
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    split: Mapped[str] = mapped_column(String(16), default="")
    status: Mapped[str] = mapped_column(String(16), default="unlabeled", index=True)
    source: Mapped[str] = mapped_column(String(16), default="upload")
    video_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    frame_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Annotation(Base):
    __tablename__ = "annotations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    image_id: Mapped[str] = mapped_column(String(16), ForeignKey("images.id"), index=True)
    class_id: Mapped[int] = mapped_column(Integer, ForeignKey("label_classes.id"), index=True)
    x_center: Mapped[float] = mapped_column(Float)
    y_center: Mapped[float] = mapped_column(Float)
    width: Mapped[float] = mapped_column(Float)
    height: Mapped[float] = mapped_column(Float)
    shape: Mapped[str] = mapped_column(String(16), default="rect")
    points_json: Mapped[str] = mapped_column(Text, default="[]")
    source: Mapped[str] = mapped_column(String(16), default="manual")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)


class VideoJob(Base):
    __tablename__ = "video_jobs"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(String(16), ForeignKey("datasets.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    file_ext: Mapped[str] = mapped_column(String(8), default="")
    status: Mapped[str] = mapped_column(String(16), default="uploaded", index=True)
    mode: Mapped[str] = mapped_column(String(16))
    fps: Mapped[float] = mapped_column(Float, default=1.0)
    scene_threshold: Mapped[float] = mapped_column(Float, default=0.18)
    max_frames: Mapped[int] = mapped_column(Integer, default=300)
    decoder: Mapped[str] = mapped_column(String(16), default="")
    extracted: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TrainRun(Base):
    __tablename__ = "train_runs"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(String(16), ForeignKey("datasets.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    base_model: Mapped[str] = mapped_column(String(64))
    epochs: Mapped[int] = mapped_column(Integer)
    imgsz: Mapped[int] = mapped_column(Integer)
    batch: Mapped[int] = mapped_column(Integer)
    device: Mapped[str] = mapped_column(String(16), default="auto")
    patience: Mapped[int] = mapped_column(Integer, default=20)
    current_epoch: Mapped[int] = mapped_column(Integer, default=0)
    best_map50: Mapped[float | None] = mapped_column(Float, nullable=True)
    metrics_json: Mapped[str] = mapped_column(Text, default="{}")
    log: Mapped[str] = mapped_column(Text, default="")
    class_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    weights_path: Mapped[str] = mapped_column(Text, default="")
    onnx_path: Mapped[str] = mapped_column(Text, default="")
    folder_id: Mapped[str] = mapped_column(String(16), default="")
    folder_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ArchiveLog(Base):
    __tablename__ = "archive_logs"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(String(16), ForeignKey("datasets.id"), index=True)
    action: Mapped[str] = mapped_column(String(16))
    folder_name: Mapped[str] = mapped_column(String(255))
    archive_folder_id: Mapped[str] = mapped_column(String(16), default="")
    image_count: Mapped[int] = mapped_column(Integer, default=0)
    bytes_freed: Mapped[int] = mapped_column(Integer, default=0)
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="{}")


class PrelabelJob(Base):
    __tablename__ = "prelabel_jobs"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(String(16), ForeignKey("datasets.id"), index=True)
    run_id: Mapped[str] = mapped_column(String(16), index=True)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.25)
    folder_id: Mapped[str] = mapped_column(String(16), default="")
    folder_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    total: Mapped[int] = mapped_column(Integer, default=0)
    done: Mapped[int] = mapped_column(Integer, default=0)
    labeled: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
