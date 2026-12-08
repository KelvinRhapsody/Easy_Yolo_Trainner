"""把上传的影片抽成图片，并写入资料集。"""

from __future__ import annotations

import logging
import shutil

from PIL import Image

from app.config import get_data_dir
from app.database import SessionLocal
from app.models import ImageItem, VideoJob
from app.services.folders import ensure_named_folder
from app.services.paths import image_file, raw_dir, video_file
from app.services.video import extract_frames
from app.utils import new_id, utcnow

logger = logging.getLogger(__name__)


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
            job.extracted = count
            job.decoder = decoder_name
            db.commit()

        frames, decoder = extract_frames(
            source,
            temp_dir,
            job.mode,
            job.fps,
            job.scene_threshold,
            job.max_frames,
            on_progress,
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
        job.finished_at = utcnow()
        db.commit()
    except Exception as exc:
        logger.exception("影片抽帧失败")
        db.rollback()
        job = db.get(VideoJob, job_id)
        if job is not None:
            job.status = "failed"
            job.error = str(exc)[:4000]
            job.finished_at = utcnow()
            db.commit()
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
        db.close()
