"""把资料库里已确认的框写成 Ultralytics 可读的 YOLO 目录。"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Annotation, ImageItem, LabelClass
from app.services.paths import image_file, yolo_root


@dataclass
class MaterializeResult:
    root: str
    yaml_path: str
    train_count: int
    val_count: int
    class_names: list[str]
    class_ids: list[int]
    warnings: list[str] = field(default_factory=list)


def materialize_dataset(db: Session, dataset_id: str, val_ratio: float, folder_id: str | None = None) -> MaterializeResult:
    classes = db.scalars(
        select(LabelClass).where(LabelClass.dataset_id == dataset_id).order_by(LabelClass.yolo_index.asc())
    ).all()
    if not classes:
        raise ValueError("请先建立至少一个标注类别")

    query = select(ImageItem).where(ImageItem.dataset_id == dataset_id, ImageItem.status == "confirmed")
    if folder_id:
        query = query.where(ImageItem.folder_id == folder_id)
    images = db.scalars(query).all()
    if not images:
        if folder_id:
            raise ValueError("这个文件夹里没有已确认的图片")
        raise ValueError("没有已确认的图片。请先标注并保存，或在图片列表把预标注结果纳入训练集。")

    usable: list[ImageItem] = []
    warnings: list[str] = []
    for image in images:
        path = image_file(image.dataset_id, image.id, image.file_ext)
        if not path.exists():
            warnings.append(f"缺少档案，已跳过 {image.id}")
            continue
        usable.append(image)
    if not usable:
        raise ValueError("已确认图片的档案都不存在")

    train_images, val_images = _assign_splits(usable, val_ratio)
    root = yolo_root(dataset_id)
    if root.exists():
        shutil.rmtree(root)
    for split in ("train", "val"):
        (root / "images" / split).mkdir(parents=True, exist_ok=True)
        (root / "labels" / split).mkdir(parents=True, exist_ok=True)

    image_ids = [image.id for image in usable]
    annotations = db.scalars(select(Annotation).where(Annotation.image_id.in_(image_ids))).all()
    by_image: dict[str, list[Annotation]] = {}
    for ann in annotations:
        by_image.setdefault(ann.image_id, []).append(ann)

    compact = {label.id: index for index, label in enumerate(classes)}

    def write_split(split: str, rows: list[ImageItem]) -> None:
        for image in rows:
            src = image_file(image.dataset_id, image.id, image.file_ext)
            dst = root / "images" / split / f"{image.id}{image.file_ext}"
            shutil.copy2(src, dst)
            lines: list[str] = []
            for ann in by_image.get(image.id, []):
                class_index = compact.get(ann.class_id)
                if class_index is None:
                    continue
                lines.append(
                    f"{class_index} {ann.x_center:.6f} {ann.y_center:.6f} {ann.width:.6f} {ann.height:.6f}"
                )
            (root / "labels" / split / f"{image.id}.txt").write_text("\n".join(lines), encoding="utf-8")

    write_split("train", train_images)
    write_split("val", val_images)

    names = [label.name for label in classes]
    yaml_path = root / "data.yaml"
    payload = {
        "path": root.as_posix(),
        "train": "images/train",
        "val": "images/val",
        "names": names,
    }
    yaml_path.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return MaterializeResult(
        root=str(root),
        yaml_path=str(yaml_path),
        train_count=len(train_images),
        val_count=len(val_images),
        class_names=names,
        class_ids=[label.id for label in classes],
        warnings=warnings,
    )


def _assign_splits(images: list[ImageItem], val_ratio: float) -> tuple[list[ImageItem], list[ImageItem]]:
    ordered = sorted(images, key=lambda image: image.id)
    if len(ordered) == 1:
        ordered[0].split = "train"
        return ordered, list(ordered)
    n_val = int(round(len(ordered) * val_ratio))
    n_val = min(max(n_val, 1), len(ordered) - 1)
    val_images = ordered[-n_val:]
    train_images = ordered[:-n_val]
    val_ids = {image.id for image in val_images}
    for image in ordered:
        image.split = "val" if image.id in val_ids else "train"
    return train_images, val_images
