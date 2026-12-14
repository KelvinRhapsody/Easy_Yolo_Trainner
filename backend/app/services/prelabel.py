"""用某个训练版本的权重，对尚未确认的图片写 AI 框，供人工再改。"""

from __future__ import annotations

import json
import logging

from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import Annotation, ImageItem, PrelabelJob, TrainRun
from app.services.paths import stored_image_path
from app.services.shapes import dump_points
from app.utils import clamp_box, utcnow

logger = logging.getLogger(__name__)


def execute_prelabel(job_id: str, image_ids: list[str] | None, overwrite_manual: bool) -> None:
    db = SessionLocal()
    try:
        job = db.get(PrelabelJob, job_id)
        if job is None:
            return
        run = db.get(TrainRun, job.run_id)
        if run is None or run.status != "succeeded" or not run.weights_path:
            _fail(db, job, "请选择一个已完成且含权重的训练版本")
            return
        try:
            class_ids = json.loads(run.class_ids_json or "[]")
        except json.JSONDecodeError:
            class_ids = []
        if not class_ids:
            _fail(db, job, "这个训练版本没有类别对照，无法写回标注")
            return
        try:
            from ultralytics import YOLO
        except ImportError:
            _fail(db, job, "未安装 ultralytics，无法预标注")
            return

        query = select(ImageItem).where(ImageItem.dataset_id == job.dataset_id)
        if image_ids:
            query = query.where(ImageItem.id.in_(image_ids))
        else:
            query = query.where(ImageItem.status != "confirmed")
        if job.folder_ids_json and job.folder_ids_json not in ("", "[]"):
            try:
                chosen = json.loads(job.folder_ids_json)
            except json.JSONDecodeError:
                chosen = []
            if chosen:
                query = query.where(ImageItem.folder_id.in_(chosen))
        elif job.folder_id:
            query = query.where(ImageItem.folder_id == job.folder_id)
        images = db.scalars(query.order_by(ImageItem.created_at.asc(), ImageItem.frame_index.asc())).all()
        targets = [image for image in images if stored_image_path(image).exists()]
        job.total = len(targets)
        job.status = "running"
        db.commit()
        if not targets:
            job.status = "succeeded"
            job.finished_at = utcnow()
            db.commit()
            return

        model = YOLO(run.weights_path)
        predict_kwargs = {"conf": job.confidence, "verbose": False, "stream": True}
        if run.device and run.device != "auto":
            predict_kwargs["device"] = run.device
        paths = [str(stored_image_path(image)) for image in targets]
        results = model.predict(source=paths, **predict_kwargs)
        for image, result in zip(targets, results):
            _write_predictions(db, image, result, class_ids, overwrite_manual)
            job.done += 1
            if image.status == "prelabeled":
                job.labeled += 1
            if job.done % 2 == 0:
                db.commit()
        job.status = "succeeded"
        job.finished_at = utcnow()
        db.commit()
    except Exception as exc:
        logger.exception("预标注失败")
        db.rollback()
        job = db.get(PrelabelJob, job_id)
        if job is not None:
            _fail(db, job, str(exc))
    finally:
        db.close()


def _write_predictions(db, image: ImageItem, result, class_ids: list[int], overwrite_manual: bool) -> None:
    if overwrite_manual:
        db.query(Annotation).filter(Annotation.image_id == image.id).delete(synchronize_session=False)
    else:
        db.query(Annotation).filter(Annotation.image_id == image.id, Annotation.source == "ai").delete(
            synchronize_session=False
        )
    boxes = getattr(result, "boxes", None)
    added = 0
    if boxes is not None and len(boxes):
        xywhn = boxes.xywhn.tolist()
        classes = boxes.cls.tolist()
        confs = boxes.conf.tolist() if boxes.conf is not None else [None] * len(classes)
        for (x_center, y_center, width, height), class_index, confidence in zip(xywhn, classes, confs):
            index = int(class_index)
            if index < 0 or index >= len(class_ids):
                continue
            x_center, y_center, width, height = clamp_box(x_center, y_center, width, height)
            corners = [
                (x_center - width / 2, y_center - height / 2),
                (x_center + width / 2, y_center + height / 2),
            ]
            db.add(
                Annotation(
                    image_id=image.id,
                    class_id=int(class_ids[index]),
                    x_center=x_center,
                    y_center=y_center,
                    width=width,
                    height=height,
                    shape="rect",
                    points_json=dump_points(corners),
                    source="ai",
                    confidence=float(confidence) if confidence is not None else None,
                )
            )
            added += 1
    manual_left = db.scalar(
        select(func.count()).select_from(Annotation).where(
            Annotation.image_id == image.id,
            Annotation.source == "manual",
        )
    ) or 0
    if added:
        image.status = "prelabeled"
    elif not manual_left:
        image.status = "unlabeled"


def _fail(db, job: PrelabelJob, message: str) -> None:
    job.status = "failed"
    job.error = message[:4000]
    job.finished_at = utcnow()
    db.commit()
