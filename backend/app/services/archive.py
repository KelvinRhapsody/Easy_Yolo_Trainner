from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import yaml
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import ALLOWED_VIDEO_EXT, get_data_dir
from app.models import Annotation, ImageFolder, ImageItem, LabelClass
from app.services.paths import image_file, video_file, yolo_root
from app.services.shapes import load_points
from app.utils import safe_stem, utcnow


def archive_folder(db: Session, folder: ImageFolder) -> dict:
    images = db.scalars(
        select(ImageItem).where(ImageItem.folder_id == folder.id, ImageItem.status == "confirmed")
    ).all()
    usable = [image for image in images if image_file(image.dataset_id, image.id, image.file_ext).exists()]
    if not usable:
        raise ValueError("这个文件夹里没有已确认、且档案还在的图片")

    classes = db.scalars(
        select(LabelClass).where(LabelClass.dataset_id == folder.dataset_id).order_by(LabelClass.yolo_index.asc())
    ).all()
    compact = {label.id: index for index, label in enumerate(classes)}
    names = {label.id: label.name for label in classes}
    archive_dir = get_data_dir() / "archives"
    archive_dir.mkdir(parents=True, exist_ok=True)
    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    zip_path = archive_dir / f"{safe_stem(folder.name)}-{stamp}.zip"

    freed = 0
    manifest_images = []
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for image in usable:
            src = image_file(image.dataset_id, image.id, image.file_ext)
            archive.write(src, f"images/{image.id}{image.file_ext}")
            rows = db.scalars(select(Annotation).where(Annotation.image_id == image.id)).all()
            lines = []
            shapes = []
            for row in rows:
                class_index = compact.get(row.class_id)
                if class_index is None:
                    continue
                lines.append(
                    f"{class_index} {row.x_center:.6f} {row.y_center:.6f} {row.width:.6f} {row.height:.6f}"
                )
                points = load_points(row.points_json)
                shapes.append(
                    {
                        "label": names.get(row.class_id, ""),
                        "shape": row.shape or "rect",
                        "points": [[x * image.width, y * image.height] for x, y in points],
                        "source": row.source,
                    }
                )
            archive.writestr(f"labels/{image.id}.txt", "\n".join(lines))
            manifest_images.append(
                {
                    "file": f"images/{image.id}{image.file_ext}",
                    "width": image.width,
                    "height": image.height,
                    "shapes": shapes,
                }
            )
        archive.writestr(
            "shapes.json",
            json.dumps({"folder": folder.name, "images": manifest_images}, ensure_ascii=False, indent=2),
        )
        archive.writestr(
            "data.yaml",
            yaml.safe_dump(
                {"names": [label.name for label in classes], "train": "images", "val": "images"},
                allow_unicode=True,
                sort_keys=False,
            ),
        )

    image_ids = [image.id for image in usable]
    for image in usable:
        path = image_file(image.dataset_id, image.id, image.file_ext)
        if path.exists():
            freed += path.stat().st_size
            path.unlink()
    db.execute(delete(Annotation).where(Annotation.image_id.in_(image_ids)))
    db.execute(delete(ImageItem).where(ImageItem.id.in_(image_ids)))

    remaining = db.scalar(
        select(ImageItem.id).where(ImageItem.dataset_id == folder.dataset_id, ImageItem.status == "confirmed").limit(1)
    )
    if remaining is None:
        yolo_dir = yolo_root(folder.dataset_id)
        freed += _dir_size(yolo_dir)
        if yolo_dir.exists():
            shutil.rmtree(yolo_dir, ignore_errors=True)

    if folder.video_id:
        left = db.scalar(
            select(ImageItem.id).where(ImageItem.video_id == folder.video_id).limit(1)
        )
        if left is None:
            for ext in ALLOWED_VIDEO_EXT:
                video = video_file(folder.video_id, ext)
                if video.exists():
                    freed += video.stat().st_size
                    video.unlink()

    return {
        "zip_path": str(zip_path),
        "image_count": len(usable),
        "bytes_freed": freed,
        "folder_name": folder.name,
    }


def cleanup_training_cache(dataset_id: str) -> dict:
    runs = get_data_dir() / "runs" / dataset_id
    freed = _dir_size(runs)
    if runs.exists():
        shutil.rmtree(runs, ignore_errors=True)
    return {"bytes_freed": freed, "path": str(runs)}


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                continue
    return total
