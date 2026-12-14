"""把已确认的图片挪进归档库，删掉原来的工作文件夹，并留下日志。"""

from __future__ import annotations

import shutil
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import ALLOWED_VIDEO_EXT
from app.models import Annotation, ArchiveLog, ImageFolder, ImageItem, VideoJob
from app.services.paths import image_file, stored_image_path, video_file, yolo_root
from app.utils import new_id, utcnow


def archive_folder(db: Session, folder: ImageFolder) -> dict:
    if folder.archived:
        raise ValueError("这个文件夹已经在归档库里")
    images = db.scalars(select(ImageItem).where(ImageItem.folder_id == folder.id)).all()
    kept = [image for image in images if image.status == "confirmed" and stored_image_path(image).exists()]
    if not kept:
        raise ValueError("没有已确认的图片可归档。若这批图不需要了，请直接删除该文件夹。")

    archive = ImageFolder(
        id=new_id(),
        dataset_id=folder.dataset_id,
        name=folder.name,
        video_id=None,
        archived=True,
        archived_at=utcnow(),
    )
    db.add(archive)
    db.flush()
    dest_dir = image_file(folder.dataset_id, "placeholder", ".jpg", "archive").parent
    dest_dir.mkdir(parents=True, exist_ok=True)

    freed = 0
    for image in kept:
        src = stored_image_path(image)
        dest = image_file(image.dataset_id, image.id, image.file_ext, "archive")
        if src.resolve() != dest.resolve():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), dest)
        image.location = "archive"
        image.folder_id = archive.id
        image.video_id = None

    dropped = [image for image in images if image.id not in {item.id for item in kept}]
    for image in dropped:
        path = stored_image_path(image)
        if path.exists():
            freed += path.stat().st_size
            path.unlink()
        db.execute(delete(Annotation).where(Annotation.image_id == image.id))
        db.delete(image)

    if folder.video_id:
        for ext in ALLOWED_VIDEO_EXT:
            video = video_file(folder.video_id, ext)
            if video.exists():
                freed += video.stat().st_size
                video.unlink()

    source_name = folder.name
    db.flush()
    db.delete(folder)

    yolo_dir = yolo_root(archive.dataset_id)
    freed += _dir_size(yolo_dir)
    if yolo_dir.exists():
        shutil.rmtree(yolo_dir, ignore_errors=True)

    detail = f"保留 {len(kept)} 张已确认图片，删除未确认 {len(dropped)} 张，并移除原始资料夹「{source_name}」。"
    db.add(
        ArchiveLog(
            id=new_id(),
            dataset_id=archive.dataset_id,
            action="archived",
            folder_name=source_name,
            archive_folder_id=archive.id,
            image_count=len(kept),
            bytes_freed=freed,
            detail=detail,
        )
    )
    return {
        "archive_folder_id": archive.id,
        "image_count": len(kept),
        "bytes_freed": freed,
        "folder_name": source_name,
        "detail": detail,
    }


def delete_folder(db: Session, folder: ImageFolder) -> dict:
    if folder.video_id:
        job = db.get(VideoJob, folder.video_id)
        if job is not None and job.status in ("queued", "running"):
            raise ValueError("这个影片还在切帧，等它结束再删除")
    images = db.scalars(select(ImageItem).where(ImageItem.folder_id == folder.id)).all()
    freed = 0
    for image in images:
        path = stored_image_path(image)
        if path.exists():
            freed += path.stat().st_size
            path.unlink()
        db.execute(delete(Annotation).where(Annotation.image_id == image.id))
        db.delete(image)
    if folder.video_id and not folder.archived:
        for ext in ALLOWED_VIDEO_EXT:
            video = video_file(folder.video_id, ext)
            if video.exists():
                freed += video.stat().st_size
                video.unlink()
    name = folder.name
    dataset_id = folder.dataset_id
    archived = folder.archived
    db.flush()
    db.delete(folder)
    action = "deleted" if archived else "discarded"
    detail = (
        f"删除归档「{name}」，共 {len(images)} 张。"
        if archived
        else f"删除工作文件夹「{name}」，未进入归档，共 {len(images)} 张。"
    )
    db.add(
        ArchiveLog(
            id=new_id(),
            dataset_id=dataset_id,
            action=action,
            folder_name=name,
            archive_folder_id="",
            image_count=len(images),
            bytes_freed=freed,
            detail=detail,
        )
    )
    return {"folder_name": name, "image_count": len(images), "bytes_freed": freed, "detail": detail}


def cleanup_training_cache(dataset_id: str) -> dict:
    from app.config import get_data_dir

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
