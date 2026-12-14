"""把上传的影片抽成图片，并写入资料集。"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from PIL import Image

from app.config import get_data_dir
from app.database import SessionLocal
from app.models import ImageItem, VideoJob
from app.services.folders import ensure_named_folder
from app.services.paths import image_file, raw_dir, video_file
from app.services.video import extract_frames
from app.utils import new_id, utcnow

logger = logging.getLogger(__name__)


def reap_orphan_video_jobs(db) -> int:
    """线程已经不在了，但状态仍是排队或切帧中时，解除锁定。"""
    from app.services.workers import is_running

    if is_running("video-batch"):
        return 0
    rows = db.query(VideoJob).filter(VideoJob.status.in_(("queued", "running"))).all()
    for row in rows:
        row.status = "failed"
        row.error = "切帧已中断，锁定已解除。可以重新开始切片，或删除这个资料夹。"
        row.finished_at = utcnow()
    return len(rows)


def execute_video_queue(job_ids: list[str]) -> None:
    for job_id in job_ids:
        db = SessionLocal()
        try:
            job = db.get(VideoJob, job_id)
            if job is None or job.status not in ("queued", "running"):
                continue
            ext = job.file_ext or Path(job.filename).suffix.lower()
        finally:
            db.close()
        execute_video_job(job_id, ext)


def execute_video_job(job_id: str, ext: str) -> None:
    db = SessionLocal()
    temp_dir = get_data_dir() / "uploads" / "frames" / job_id
    try:
        job = db.get(VideoJob, job_id)
        if job is None:
            return
        job.status = "running"
        db.commit()
        source = video_file(job_id, ext)

        def on_progress(count: int, decoder_name: str) -> None:
            try:
                job.extracted = count
                job.decoder = decoder_name
                db.commit()
            except Exception:
                db.rollback()

        frames, decoder, warning = extract_frames(
            source,
            temp_dir,
            job.mode,
            job.fps,
            job.scene_threshold,
            job.max_frames,
            on_progress,
            job_id,
        )
        job.decoder = decoder
        folder = ensure_named_folder(db, job.dataset_id, job.filename, job.id)
        raw_dir(job.dataset_id).mkdir(parents=True, exist_ok=True)
        for index, frame_path in enumerate(frames):
            image_id = new_id()
            dest = image_file(job.dataset_id, image_id, ".jpg")
            shutil.move(str(frame_path), dest)
            with Image.open(dest) as image:
                width, height = image.size
            db.add(
                ImageItem(
                    id=image_id,
                    dataset_id=job.dataset_id,
                    file_ext=".jpg",
                    original_name=f"{job.filename}-frame-{index:04d}.jpg",
                    width=width,
                    height=height,
                    status="unlabeled",
                    source="video",
                    video_id=job.id,
                    folder_id=folder.id,
                    frame_index=index,
                )
            )
            job.extracted = index + 1
            if index % 5 == 0:
                db.commit()
        job.status = "succeeded"
        job.error = (warning or "")[:4000]
        job.finished_at = utcnow()
        db.commit()
    except Exception as exc:
        logger.exception("影片抽帧失败")
        db.rollback()
        job = db.get(VideoJob, job_id)
        if job is not None and job.status in ("queued", "running"):
            job.status = "failed"
            job.error = str(exc)[:4000]
            job.finished_at = utcnow()
            db.commit()
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
        try:
            stuck = db.get(VideoJob, job_id)
            if stuck is not None and stuck.status in ("queued", "running"):
                stuck.status = "failed"
                stuck.error = stuck.error or "切帧中断，锁定已解除。可以重新切片或删除资料夹。"
                stuck.finished_at = utcnow()
                db.commit()
        except Exception:
            logger.exception("解除切帧锁定失败")
        db.close()
