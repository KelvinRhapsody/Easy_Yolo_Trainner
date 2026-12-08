from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ImageFolder
from app.utils import new_id


def unique_folder_name(db: Session, dataset_id: str, name: str) -> str:
    candidate = name.strip() or "未命名文件夹"
    index = 2
    while db.scalars(
        select(ImageFolder).where(ImageFolder.dataset_id == dataset_id, ImageFolder.name == candidate)
    ).first():
        candidate = f"{name.strip()} ({index})"
        index += 1
    return candidate


def ensure_named_folder(db: Session, dataset_id: str, name: str, video_id: str | None = None) -> ImageFolder:
    if video_id:
        existing = db.scalars(select(ImageFolder).where(ImageFolder.video_id == video_id)).first()
        if existing:
            return existing
        folder = ImageFolder(
            id=new_id(),
            dataset_id=dataset_id,
            name=unique_folder_name(db, dataset_id, name),
            video_id=video_id,
        )
        db.add(folder)
        db.flush()
        return folder
    existing = db.scalars(
        select(ImageFolder).where(
            ImageFolder.dataset_id == dataset_id,
            ImageFolder.name == name,
            ImageFolder.video_id.is_(None),
        )
    ).first()
    if existing:
        return existing
    folder = ImageFolder(id=new_id(), dataset_id=dataset_id, name=name, video_id=None)
    db.add(folder)
    db.flush()
    return folder
