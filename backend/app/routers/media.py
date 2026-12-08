from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import ALLOWED_IMAGE_EXT, ALLOWED_VIDEO_EXT
from app.database import get_db
from app.models import Annotation, Dataset, ImageFolder, ImageItem, LabelClass, VideoJob
from app.schemas import (
    AnnotationOut,
    AnnotationPut,
    ArchiveOut,
    FolderCreate,
    FolderOut,
    ImageListOut,
    ImageOut,
    ImageStatusIn,
    UploadImagesOut,
    VideoCreateQuery,
    VideoOut,
)
from app.services.archive import archive_folder
from app.services.folders import ensure_named_folder
from app.services.paths import image_file, raw_dir, video_file
from app.services.shapes import dump_points, load_points, normalize_shape, parse_points
from app.services.video_jobs import execute_video_job
from app.services.workers import spawn
from app.utils import iso, new_id

router = APIRouter(prefix="/api")

MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".bmp": "image/bmp",
    ".webp": "image/webp",
}


def _dataset_or_404(db: Session, dataset_id: str) -> Dataset:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="资料集不存在")
    return dataset


def _image_or_404(db: Session, image_id: str) -> ImageItem:
    image = db.get(ImageItem, image_id)
    if image is None:
        raise HTTPException(status_code=404, detail="图片不存在")
    return image


def image_out(image: ImageItem, box_count: int = 0) -> ImageOut:
    return ImageOut(
        id=image.id,
        dataset_id=image.dataset_id,
        width=image.width,
        height=image.height,
        split=image.split or "",
        status=image.status,
        source=image.source,
        video_id=image.video_id,
        frame_index=image.frame_index,
        original_name=image.original_name or "",
        folder_id=image.folder_id,
        box_count=box_count,
        created_at=iso(image.created_at) or "",
        file_url=f"/api/images/{image.id}/file",
    )


def video_out(job: VideoJob) -> VideoOut:
    return VideoOut(
        id=job.id,
        dataset_id=job.dataset_id,
        filename=job.filename,
        status=job.status,
        mode=job.mode,
        fps=job.fps,
        scene_threshold=job.scene_threshold,
        max_frames=job.max_frames,
        decoder=job.decoder or "",
        extracted=job.extracted,
        error=job.error or "",
        created_at=iso(job.created_at) or "",
        finished_at=iso(job.finished_at),
    )


def annotation_out(row: Annotation) -> AnnotationOut:
    return AnnotationOut(
        id=row.id,
        image_id=row.image_id,
        class_id=row.class_id,
        x_center=row.x_center,
        y_center=row.y_center,
        width=row.width,
        height=row.height,
        source=row.source,
        confidence=row.confidence,
        shape=row.shape or "rect",
        points=load_points(row.points_json),
    )


def _box_counts(db: Session, image_ids: list[str]) -> dict[str, int]:
    if not image_ids:
        return {}
    rows = db.execute(
        select(Annotation.image_id, func.count())
        .where(Annotation.image_id.in_(image_ids))
        .group_by(Annotation.image_id)
    ).all()
    return {image_id: int(count) for image_id, count in rows}


@router.get("/datasets/{dataset_id}/images", response_model=ImageListOut)
def list_images(
    dataset_id: str,
    status: str | None = None,
    folder_id: str | None = None,
    limit: int = 200,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> ImageListOut:
    _dataset_or_404(db, dataset_id)
    limit = min(max(limit, 1), 1000)
    offset = max(offset, 0)
    filters = [ImageItem.dataset_id == dataset_id]
    if status:
        if status not in ("unlabeled", "prelabeled", "confirmed"):
            raise HTTPException(status_code=400, detail="status 无效")
        filters.append(ImageItem.status == status)
    if folder_id:
        filters.append(ImageItem.folder_id == folder_id)
    total = db.scalar(select(func.count()).select_from(ImageItem).where(*filters)) or 0
    rows = db.scalars(
        select(ImageItem)
        .where(*filters)
        .order_by(ImageItem.created_at.asc(), ImageItem.frame_index.asc())
        .offset(offset)
        .limit(limit)
    ).all()
    counts = _box_counts(db, [row.id for row in rows])
    return ImageListOut(items=[image_out(row, counts.get(row.id, 0)) for row in rows], total=int(total))


@router.post("/datasets/{dataset_id}/images", response_model=UploadImagesOut)
async def upload_images(
    dataset_id: str,
    files: list[UploadFile] = File(...),
    folder_id: str | None = Form(None),
    db: Session = Depends(get_db),
) -> UploadImagesOut:
    _dataset_or_404(db, dataset_id)
    if folder_id:
        folder = db.get(ImageFolder, folder_id)
        if folder is None or folder.dataset_id != dataset_id:
            raise HTTPException(status_code=404, detail="文件夹不存在")
    else:
        folder = ensure_named_folder(db, dataset_id, "上传图片")
        folder_id = folder.id
    if len(files) > 100:
        raise HTTPException(status_code=400, detail="一次最多上传 100 张图片")
    raw_dir(dataset_id).mkdir(parents=True, exist_ok=True)
    saved: list[ImageItem] = []
    errors: list[str] = []
    for upload in files:
        name = Path(upload.filename or "image").name
        ext = Path(name).suffix.lower()
        if ext not in ALLOWED_IMAGE_EXT:
            errors.append(f"{name}：不支援的图片格式")
            continue
        data = await upload.read()
        if not data:
            errors.append(f"{name}：档案是空的")
            continue
        image_id = new_id()
        path = image_file(dataset_id, image_id, ext)
        path.write_bytes(data)
        try:
            with Image.open(path) as image:
                fixed = ImageOps.exif_transpose(image)
                fixed.load()
                width, height = fixed.size
                baked = fixed.copy()
        except (UnidentifiedImageError, OSError):
            path.unlink(missing_ok=True)
            errors.append(f"{name}：无法解析图片")
            continue
        if width < 2 or height < 2:
            path.unlink(missing_ok=True)
            errors.append(f"{name}：图片太小")
            continue
        try:
            if ext in {".jpg", ".jpeg", ".bmp"}:
                baked.convert("RGB").save(path, quality=95)
            elif ext == ".png":
                baked.save(path)
            else:
                baked.convert("RGB").save(path, quality=95)
        except OSError:
            path.unlink(missing_ok=True)
            errors.append(f"{name}：无法保存图片")
            continue
        item = ImageItem(
            id=image_id,
            dataset_id=dataset_id,
            file_ext=ext,
            original_name=name,
            width=width,
            height=height,
            status="unlabeled",
            source="upload",
            folder_id=folder_id,
        )
        db.add(item)
        saved.append(item)
    if not saved and errors:
        raise HTTPException(status_code=400, detail="；".join(errors))
    db.flush()
    return UploadImagesOut(items=[image_out(item, 0) for item in saved], errors=errors)


@router.get("/images/{image_id}", response_model=ImageOut)
def get_image(image_id: str, db: Session = Depends(get_db)) -> ImageOut:
    image = _image_or_404(db, image_id)
    count = db.scalar(select(func.count()).select_from(Annotation).where(Annotation.image_id == image.id)) or 0
    return image_out(image, int(count))


@router.get("/images/{image_id}/file")
def get_image_file(image_id: str, db: Session = Depends(get_db)):
    image = _image_or_404(db, image_id)
    path = image_file(image.dataset_id, image.id, image.file_ext)
    if not path.exists():
        raise HTTPException(status_code=404, detail="图片档案不存在")
    return FileResponse(path, media_type=MEDIA_TYPES.get(image.file_ext, "application/octet-stream"))


@router.delete("/images/{image_id}")
def remove_image(image_id: str, db: Session = Depends(get_db)) -> dict:
    image = _image_or_404(db, image_id)
    db.execute(delete(Annotation).where(Annotation.image_id == image.id))
    path = image_file(image.dataset_id, image.id, image.file_ext)
    db.delete(image)
    path.unlink(missing_ok=True)
    return {"ok": True}


@router.patch("/images/{image_id}/status", response_model=ImageOut)
def set_image_status(image_id: str, body: ImageStatusIn, db: Session = Depends(get_db)) -> ImageOut:
    image = _image_or_404(db, image_id)
    image.status = body.status
    db.flush()
    count = db.scalar(select(func.count()).select_from(Annotation).where(Annotation.image_id == image.id)) or 0
    return image_out(image, int(count))


@router.get("/images/{image_id}/annotations", response_model=list[AnnotationOut])
def list_annotations(image_id: str, db: Session = Depends(get_db)) -> list[AnnotationOut]:
    _image_or_404(db, image_id)
    rows = db.scalars(select(Annotation).where(Annotation.image_id == image_id).order_by(Annotation.id.asc())).all()
    return [annotation_out(row) for row in rows]


@router.put("/images/{image_id}/annotations", response_model=list[AnnotationOut])
def replace_annotations(image_id: str, body: AnnotationPut, db: Session = Depends(get_db)) -> list[AnnotationOut]:
    image = _image_or_404(db, image_id)
    class_ids = {
        row.id
        for row in db.scalars(select(LabelClass).where(LabelClass.dataset_id == image.dataset_id)).all()
    }
    for box in body.boxes:
        if box.class_id not in class_ids:
            raise HTTPException(status_code=400, detail=f"类别 {box.class_id} 不属于这个资料集")
    db.execute(delete(Annotation).where(Annotation.image_id == image.id))
    created: list[Annotation] = []
    for box in body.boxes:
        kind, points, x_center, y_center, width, height = normalize_shape(
            box.shape,
            parse_points(box.points),
            box.x_center,
            box.y_center,
            box.width,
            box.height,
        )
        row = Annotation(
            image_id=image.id,
            class_id=box.class_id,
            x_center=x_center,
            y_center=y_center,
            width=width,
            height=height,
            shape=kind,
            points_json=dump_points(points),
            source=box.source,
            confidence=box.confidence,
        )
        db.add(row)
        created.append(row)
    if body.confirm:
        image.status = "confirmed"
    elif created:
        image.status = "prelabeled"
    else:
        image.status = "unlabeled"
    db.flush()
    return [annotation_out(row) for row in created]


@router.delete("/images/{image_id}/ai-boxes")
def clear_ai_boxes(image_id: str, db: Session = Depends(get_db)) -> dict:
    image = _image_or_404(db, image_id)
    db.execute(delete(Annotation).where(Annotation.image_id == image.id, Annotation.source == "ai"))
    left = db.scalar(select(func.count()).select_from(Annotation).where(Annotation.image_id == image.id)) or 0
    if image.status != "confirmed":
        image.status = "prelabeled" if left else "unlabeled"
    return {"ok": True, "box_count": int(left)}


@router.get("/datasets/{dataset_id}/videos", response_model=list[VideoOut])
def list_videos(dataset_id: str, db: Session = Depends(get_db)) -> list[VideoOut]:
    _dataset_or_404(db, dataset_id)
    rows = db.scalars(select(VideoJob).where(VideoJob.dataset_id == dataset_id).order_by(VideoJob.created_at.desc())).all()
    return [video_out(row) for row in rows]


@router.get("/videos/{video_id}", response_model=VideoOut)
def get_video(video_id: str, db: Session = Depends(get_db)) -> VideoOut:
    job = db.get(VideoJob, video_id)
    if job is None:
        raise HTTPException(status_code=404, detail="影片任务不存在")
    return video_out(job)


@router.post("/datasets/{dataset_id}/videos", response_model=VideoOut)
async def upload_video(
    dataset_id: str,
    file: UploadFile = File(...),
    mode: str = Form("fps"),
    fps: float = Form(1.0),
    scene_threshold: float = Form(0.18),
    max_frames: int = Form(300),
    db: Session = Depends(get_db),
) -> VideoOut:
    _dataset_or_404(db, dataset_id)
    try:
        params = VideoCreateQuery(mode=mode, fps=fps, scene_threshold=scene_threshold, max_frames=max_frames)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail="抽帧参数不正确") from exc
    active = db.scalar(select(func.count()).select_from(VideoJob).where(VideoJob.status.in_(("queued", "running")))) or 0
    if active:
        raise HTTPException(status_code=409, detail="已有影片正在抽帧")
    filename = Path(file.filename or "video").name
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_VIDEO_EXT:
        raise HTTPException(status_code=400, detail="不支援的影片格式，请用 mp4、avi、mov、mkv 或 webm")
    job_id = new_id()
    path = video_file(job_id, ext)
    path.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    try:
        with path.open("wb") as handle:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                handle.write(chunk)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    if size == 0:
        path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="影片是空的")
    job = VideoJob(
        id=job_id,
        dataset_id=dataset_id,
        filename=filename,
        status="queued",
        mode=params.mode,
        fps=params.fps,
        scene_threshold=params.scene_threshold,
        max_frames=params.max_frames,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    try:
        spawn(f"video:{job.id}", execute_video_job, (job.id, ext))
    except RuntimeError as exc:
        job.status = "failed"
        job.error = str(exc)
        db.commit()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return video_out(job)


def _folder_out(db: Session, folder: ImageFolder) -> FolderOut:
    image_count = db.scalar(select(func.count()).select_from(ImageItem).where(ImageItem.folder_id == folder.id)) or 0
    confirmed = db.scalar(
        select(func.count()).select_from(ImageItem).where(
            ImageItem.folder_id == folder.id, ImageItem.status == "confirmed"
        )
    ) or 0
    return FolderOut(
        id=folder.id,
        dataset_id=folder.dataset_id,
        name=folder.name,
        video_id=folder.video_id,
        image_count=int(image_count),
        confirmed_count=int(confirmed),
        created_at=iso(folder.created_at) or "",
    )


@router.get("/datasets/{dataset_id}/folders", response_model=list[FolderOut])
def list_folders(dataset_id: str, db: Session = Depends(get_db)) -> list[FolderOut]:
    _dataset_or_404(db, dataset_id)
    rows = db.scalars(
        select(ImageFolder).where(ImageFolder.dataset_id == dataset_id).order_by(ImageFolder.created_at.asc())
    ).all()
    return [_folder_out(db, row) for row in rows]


@router.post("/datasets/{dataset_id}/folders", response_model=FolderOut)
def create_folder(dataset_id: str, body: FolderCreate, db: Session = Depends(get_db)) -> FolderOut:
    _dataset_or_404(db, dataset_id)
    folder = ensure_named_folder(db, dataset_id, body.name.strip())
    return _folder_out(db, folder)


@router.post("/folders/{folder_id}/archive", response_model=ArchiveOut)
def archive_and_clean(folder_id: str, db: Session = Depends(get_db)) -> ArchiveOut:
    folder = db.get(ImageFolder, folder_id)
    if folder is None:
        raise HTTPException(status_code=404, detail="文件夹不存在")
    try:
        result = archive_folder(db, folder)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ArchiveOut(**result)
