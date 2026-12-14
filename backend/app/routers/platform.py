from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import ALLOWED_DEVICES, ALLOWED_IMGSZ, ALLOWED_MODELS, PALETTE
from app.database import get_db
from app.models import (
    Annotation,
    ArchiveLog,
    AppSetting,
    Dataset,
    ImageFolder,
    ImageItem,
    LabelClass,
    PrelabelJob,
    TrainRun,
    VideoJob,
)
from app.schemas import (
    ClassCreate,
    ClassOut,
    ClassPatch,
    DatasetCreate,
    DatasetOut,
    CleanupOut,
    HotkeyPut,
    MaterializeOut,
    PrelabelCreate,
    PrelabelOut,
    TrainCreate,
    TrainRunOut,
)
from app.services.archive import cleanup_training_cache
from app.services.hotkeys import merge_hotkeys
from app.services.paths import dataset_root
from app.services.prelabel import execute_prelabel
from app.services.trainer import execute_train, export_onnx
from app.services.workers import request_cancel, spawn
from app.services.yolo_dataset import materialize_dataset
from app.utils import iso, new_id, safe_stem, utcnow

router = APIRouter(prefix="/api")


def _dataset_or_404(db: Session, dataset_id: str) -> Dataset:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="资料集不存在")
    return dataset


def _counts(db: Session, dataset_id: str) -> dict[str, int]:
    class_count = db.scalar(select(func.count()).select_from(LabelClass).where(LabelClass.dataset_id == dataset_id)) or 0
    image_count = db.scalar(select(func.count()).select_from(ImageItem).where(ImageItem.dataset_id == dataset_id)) or 0
    confirmed = db.scalar(
        select(func.count()).select_from(ImageItem).where(ImageItem.dataset_id == dataset_id, ImageItem.status == "confirmed")
    ) or 0
    prelabeled = db.scalar(
        select(func.count()).select_from(ImageItem).where(
            ImageItem.dataset_id == dataset_id, ImageItem.status == "prelabeled"
        )
    ) or 0
    return {
        "class_count": int(class_count),
        "image_count": int(image_count),
        "confirmed_count": int(confirmed),
        "prelabeled_count": int(prelabeled),
    }


def _load_ids(payload: str, single: str) -> list[str]:
    try:
        chosen = json.loads(payload or "[]")
    except json.JSONDecodeError:
        chosen = []
    if not chosen and single:
        return [single]
    return [item for item in chosen if item]


def dataset_out(db: Session, dataset: Dataset) -> DatasetOut:
    return DatasetOut(
        id=dataset.id,
        name=dataset.name,
        description=dataset.description or "",
        val_ratio=dataset.val_ratio,
        created_at=iso(dataset.created_at) or "",
        **_counts(db, dataset.id),
    )


def _gpu_busy(db: Session) -> str | None:
    training = db.scalar(
        select(func.count()).select_from(TrainRun).where(TrainRun.status.in_(("queued", "running")))
    )
    if training:
        return "已有训练任务在执行"
    prelabel = db.scalar(
        select(func.count()).select_from(PrelabelJob).where(PrelabelJob.status.in_(("queued", "running")))
    )
    if prelabel:
        return "预标注进行中，请稍后再训练或再次预标注"
    return None


def run_out(db: Session, run: TrainRun) -> TrainRunOut:
    try:
        metrics = json.loads(run.metrics_json or "{}")
    except json.JSONDecodeError:
        metrics = {}
    try:
        class_ids = json.loads(run.class_ids_json or "[]")
    except json.JSONDecodeError:
        class_ids = []
    names: list[str] = []
    for class_id in class_ids:
        label = db.get(LabelClass, int(class_id))
        names.append(label.name if label else f"(已删除#{class_id})")
    weights = Path(run.weights_path) if run.weights_path else None
    onnx = Path(run.onnx_path) if run.onnx_path else None
    return TrainRunOut(
        id=run.id,
        dataset_id=run.dataset_id,
        version=run.version,
        status=run.status,
        base_model=run.base_model,
        epochs=run.epochs,
        imgsz=run.imgsz,
        batch=run.batch,
        device=run.device,
        patience=run.patience,
        current_epoch=run.current_epoch,
        best_map50=run.best_map50,
        metrics=metrics if isinstance(metrics, dict) else {},
        log=run.log or "",
        class_names=names,
        weights_ready=bool(weights and weights.exists()),
        onnx_ready=bool(onnx and onnx.exists()),
        folder_id=run.folder_id or "",
        folder_ids=_load_ids(run.folder_ids_json, run.folder_id),
        error=run.error or "",
        created_at=iso(run.created_at) or "",
        started_at=iso(run.started_at),
        finished_at=iso(run.finished_at),
    )


def prelabel_out(job: PrelabelJob) -> PrelabelOut:
    return PrelabelOut(
        id=job.id,
        dataset_id=job.dataset_id,
        run_id=job.run_id,
        status=job.status,
        confidence=job.confidence,
        total=job.total,
        done=job.done,
        labeled=job.labeled,
        error=job.error or "",
        created_at=iso(job.created_at) or "",
        finished_at=iso(job.finished_at),
    )


@router.post("/datasets", response_model=DatasetOut)
def create_dataset(body: DatasetCreate, db: Session = Depends(get_db)) -> DatasetOut:
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="名称不能为空")
    dataset = Dataset(id=new_id(), name=name, description=body.description.strip(), val_ratio=body.val_ratio)
    db.add(dataset)
    db.flush()
    (dataset_root(dataset.id) / "raw").mkdir(parents=True, exist_ok=True)
    return dataset_out(db, dataset)


@router.get("/datasets", response_model=list[DatasetOut])
def list_datasets(db: Session = Depends(get_db)) -> list[DatasetOut]:
    rows = db.scalars(select(Dataset).order_by(Dataset.created_at.desc())).all()
    return [dataset_out(db, row) for row in rows]


@router.get("/datasets/{dataset_id}", response_model=DatasetOut)
def get_dataset(dataset_id: str, db: Session = Depends(get_db)) -> DatasetOut:
    return dataset_out(db, _dataset_or_404(db, dataset_id))


@router.delete("/datasets/{dataset_id}")
def remove_dataset(dataset_id: str, db: Session = Depends(get_db)) -> dict:
    dataset = _dataset_or_404(db, dataset_id)
    image_ids = select(ImageItem.id).where(ImageItem.dataset_id == dataset.id)
    db.execute(delete(Annotation).where(Annotation.image_id.in_(image_ids)))
    db.execute(delete(ImageItem).where(ImageItem.dataset_id == dataset.id))
    db.execute(delete(ImageFolder).where(ImageFolder.dataset_id == dataset.id))
    db.execute(delete(ArchiveLog).where(ArchiveLog.dataset_id == dataset.id))
    db.execute(delete(LabelClass).where(LabelClass.dataset_id == dataset.id))
    db.execute(delete(VideoJob).where(VideoJob.dataset_id == dataset.id))
    db.execute(delete(PrelabelJob).where(PrelabelJob.dataset_id == dataset.id))
    db.execute(delete(TrainRun).where(TrainRun.dataset_id == dataset.id))
    db.delete(dataset)
    root = dataset_root(dataset_id)
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    return {"ok": True}


@router.get("/datasets/{dataset_id}/classes", response_model=list[ClassOut])
def list_classes(dataset_id: str, db: Session = Depends(get_db)) -> list[ClassOut]:
    _dataset_or_404(db, dataset_id)
    rows = db.scalars(
        select(LabelClass).where(LabelClass.dataset_id == dataset_id).order_by(LabelClass.yolo_index.asc())
    ).all()
    return [ClassOut(id=row.id, dataset_id=row.dataset_id, name=row.name, color=row.color, yolo_index=row.yolo_index) for row in rows]


@router.post("/datasets/{dataset_id}/classes", response_model=ClassOut)
def create_class(dataset_id: str, body: ClassCreate, db: Session = Depends(get_db)) -> ClassOut:
    _dataset_or_404(db, dataset_id)
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="类别名称不能为空")
    existing = db.scalars(select(LabelClass).where(LabelClass.dataset_id == dataset_id)).all()
    if any(row.name.lower() == name.lower() for row in existing):
        raise HTTPException(status_code=400, detail="已有同名类别")
    next_index = max((row.yolo_index for row in existing), default=-1) + 1
    color = body.color or PALETTE[next_index % len(PALETTE)]
    row = LabelClass(dataset_id=dataset_id, name=name, color=color, yolo_index=next_index)
    db.add(row)
    db.flush()
    return ClassOut(id=row.id, dataset_id=row.dataset_id, name=row.name, color=row.color, yolo_index=row.yolo_index)


@router.patch("/classes/{class_id}", response_model=ClassOut)
def patch_class(class_id: int, body: ClassPatch, db: Session = Depends(get_db)) -> ClassOut:
    row = db.get(LabelClass, class_id)
    if row is None:
        raise HTTPException(status_code=404, detail="类别不存在")
    if body.name is not None:
        name = body.name.strip()
        clash = db.scalars(
            select(LabelClass).where(LabelClass.dataset_id == row.dataset_id, LabelClass.id != row.id)
        ).all()
        if any(item.name.lower() == name.lower() for item in clash):
            raise HTTPException(status_code=400, detail="已有同名类别")
        row.name = name
    if body.color:
        row.color = body.color
    db.flush()
    return ClassOut(id=row.id, dataset_id=row.dataset_id, name=row.name, color=row.color, yolo_index=row.yolo_index)


@router.delete("/classes/{class_id}")
def remove_class(class_id: int, db: Session = Depends(get_db)) -> dict:
    row = db.get(LabelClass, class_id)
    if row is None:
        raise HTTPException(status_code=404, detail="类别不存在")
    db.execute(delete(Annotation).where(Annotation.class_id == row.id))
    db.delete(row)
    return {"ok": True}


@router.post("/datasets/{dataset_id}/materialize", response_model=MaterializeOut)
def materialize(dataset_id: str, folder_id: str = "", db: Session = Depends(get_db)) -> MaterializeOut:
    dataset = _dataset_or_404(db, dataset_id)
    try:
        result = materialize_dataset(db, dataset.id, dataset.val_ratio, [folder_id] if folder_id else None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return MaterializeOut(
        root=result.root,
        yaml_path=result.yaml_path,
        train_count=result.train_count,
        val_count=result.val_count,
        class_names=result.class_names,
    )


@router.post("/datasets/{dataset_id}/train", response_model=TrainRunOut)
def start_train(dataset_id: str, body: TrainCreate, db: Session = Depends(get_db)) -> TrainRunOut:
    dataset = _dataset_or_404(db, dataset_id)
    if body.base_model not in ALLOWED_MODELS:
        raise HTTPException(status_code=400, detail=f"模型必须是 {', '.join(ALLOWED_MODELS)} 之一")
    if body.device not in ALLOWED_DEVICES:
        raise HTTPException(status_code=400, detail="device 只能是 auto、cpu、0 或 1")
    if body.imgsz not in ALLOWED_IMGSZ:
        raise HTTPException(status_code=400, detail=f"imgsz 必须是 {ALLOWED_IMGSZ}")
    busy = _gpu_busy(db)
    if busy:
        raise HTTPException(status_code=409, detail=busy)
    counts = _counts(db, dataset.id)
    if counts["class_count"] < 1:
        raise HTTPException(status_code=400, detail="请先建立至少一个类别")
    chosen = [item for item in body.folder_ids if item] or ([body.folder_id] if body.folder_id else [])
    chosen = list(dict.fromkeys(chosen))
    if chosen:
        for folder_id in chosen:
            folder = db.get(ImageFolder, folder_id)
            if folder is None or folder.dataset_id != dataset.id:
                raise HTTPException(status_code=404, detail="文件夹不存在")
        confirmed = db.scalar(
            select(func.count()).select_from(ImageItem).where(
                ImageItem.folder_id.in_(chosen), ImageItem.status == "confirmed"
            )
        ) or 0
        if int(confirmed) < 1:
            raise HTTPException(status_code=400, detail="选中的文件夹里没有已确认的图片")
    elif counts["confirmed_count"] < 1:
        raise HTTPException(status_code=400, detail="请至少确认一张图片后再训练")
    version = (db.scalar(select(func.max(TrainRun.version)).where(TrainRun.dataset_id == dataset.id)) or 0) + 1
    run = TrainRun(
        id=new_id(),
        dataset_id=dataset.id,
        version=int(version),
        status="queued",
        base_model=body.base_model,
        epochs=body.epochs,
        imgsz=body.imgsz,
        batch=body.batch,
        device=body.device,
        patience=body.patience,
        folder_id=chosen[0] if len(chosen) == 1 else "",
        folder_ids_json=json.dumps(chosen),
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    try:
        spawn(f"train:{run.id}", execute_train, (run.id,))
    except RuntimeError as exc:
        run.status = "failed"
        run.error = str(exc)
        db.commit()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return run_out(db, run)


@router.get("/datasets/{dataset_id}/runs", response_model=list[TrainRunOut])
def list_runs(dataset_id: str, db: Session = Depends(get_db)) -> list[TrainRunOut]:
    _dataset_or_404(db, dataset_id)
    rows = db.scalars(select(TrainRun).where(TrainRun.dataset_id == dataset_id).order_by(TrainRun.version.desc())).all()
    return [run_out(db, row) for row in rows]


@router.get("/runs/{run_id}", response_model=TrainRunOut)
def get_run(run_id: str, db: Session = Depends(get_db)) -> TrainRunOut:
    run = db.get(TrainRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="训练版本不存在")
    return run_out(db, run)


@router.post("/runs/{run_id}/cancel", response_model=TrainRunOut)
def cancel_run(run_id: str, db: Session = Depends(get_db)) -> TrainRunOut:
    run = db.get(TrainRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="训练版本不存在")
    if run.status not in ("queued", "running"):
        raise HTTPException(status_code=400, detail="这个版本不在训练中")
    request_cancel(f"train:{run.id}")
    if run.status == "queued":
        run.status = "cancelled"
        run.finished_at = utcnow()
    return run_out(db, run)


@router.post("/runs/{run_id}/export-onnx", response_model=TrainRunOut)
def export_run_onnx(run_id: str, db: Session = Depends(get_db)) -> TrainRunOut:
    run = db.get(TrainRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="训练版本不存在")
    if not run.weights_path or not Path(run.weights_path).exists():
        raise HTTPException(status_code=400, detail="找不到 .pt 权重")
    busy = _gpu_busy(db)
    if busy:
        raise HTTPException(status_code=409, detail=busy)
    try:
        export_onnx(run_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.expire_all()
    run = db.get(TrainRun, run_id)
    return run_out(db, run)


@router.get("/runs/{run_id}/download")
def download_run(run_id: str, fmt: str = "pt", db: Session = Depends(get_db)):
    run = db.get(TrainRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="训练版本不存在")
    dataset = db.get(Dataset, run.dataset_id)
    stem = safe_stem(dataset.name if dataset else "model")
    if fmt == "pt":
        path = Path(run.weights_path) if run.weights_path else None
        filename = f"{stem}-v{run.version}.pt"
        media = "application/octet-stream"
    elif fmt == "onnx":
        path = Path(run.onnx_path) if run.onnx_path else None
        filename = f"{stem}-v{run.version}.onnx"
        media = "application/octet-stream"
    else:
        raise HTTPException(status_code=400, detail="fmt 只能是 pt 或 onnx")
    if path is None or not path.exists():
        raise HTTPException(status_code=404, detail=f"尚未产生 .{fmt} 档案")
    return FileResponse(path, filename=filename, media_type=media)


@router.post("/datasets/{dataset_id}/prelabel", response_model=PrelabelOut)
def start_prelabel(dataset_id: str, body: PrelabelCreate, db: Session = Depends(get_db)) -> PrelabelOut:
    _dataset_or_404(db, dataset_id)
    run = db.get(TrainRun, body.run_id)
    if run is None or run.dataset_id != dataset_id:
        raise HTTPException(status_code=404, detail="训练版本不存在")
    if run.status != "succeeded" or not run.weights_path or not Path(run.weights_path).exists():
        raise HTTPException(status_code=400, detail="请选择已完成且权重档存在的版本")
    busy = _gpu_busy(db)
    if busy:
        raise HTTPException(status_code=409, detail=busy)
    job = PrelabelJob(
        id=new_id(),
        dataset_id=dataset_id,
        run_id=run.id,
        status="queued",
        confidence=body.confidence,
        folder_id=body.folder_ids[0] if len(body.folder_ids) == 1 else (body.folder_id or ""),
        folder_ids_json=json.dumps(body.folder_ids or ([body.folder_id] if body.folder_id else [])),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    try:
        spawn(f"prelabel:{job.id}", execute_prelabel, (job.id, body.image_ids, body.overwrite_manual))
    except RuntimeError as exc:
        job.status = "failed"
        job.error = str(exc)
        db.commit()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return prelabel_out(job)


@router.get("/prelabel/{job_id}", response_model=PrelabelOut)
def get_prelabel(job_id: str, db: Session = Depends(get_db)) -> PrelabelOut:
    job = db.get(PrelabelJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="预标注任务不存在")
    return prelabel_out(job)


@router.get("/datasets/{dataset_id}/prelabels", response_model=list[PrelabelOut])
def list_prelabels(dataset_id: str, db: Session = Depends(get_db)) -> list[PrelabelOut]:
    _dataset_or_404(db, dataset_id)
    rows = db.scalars(
        select(PrelabelJob).where(PrelabelJob.dataset_id == dataset_id).order_by(PrelabelJob.created_at.desc())
    ).all()
    return [prelabel_out(row) for row in rows[:20]]


@router.post("/datasets/{dataset_id}/cleanup-runs", response_model=CleanupOut)
def cleanup_runs(dataset_id: str, db: Session = Depends(get_db)) -> CleanupOut:
    _dataset_or_404(db, dataset_id)
    return CleanupOut(**cleanup_training_cache(dataset_id))


@router.get("/settings/hotkeys")
def get_hotkeys(db: Session = Depends(get_db)) -> dict:
    row = db.get(AppSetting, "hotkeys")
    saved = {}
    if row and row.value:
        try:
            saved = json.loads(row.value)
        except json.JSONDecodeError:
            saved = {}
    return {"bindings": merge_hotkeys(saved if isinstance(saved, dict) else {})}


@router.put("/settings/hotkeys")
def put_hotkeys(body: HotkeyPut, db: Session = Depends(get_db)) -> dict:
    merged = merge_hotkeys(body.bindings)
    used: dict[str, str] = {}
    for action, combo in merged.items():
        if combo in used:
            raise HTTPException(status_code=400, detail=f"快捷键 {combo} 同时绑了「{used[combo]}」和「{action}」")
        used[combo] = action
    row = db.get(AppSetting, "hotkeys")
    if row is None:
        row = AppSetting(key="hotkeys", value="{}")
        db.add(row)
    row.value = json.dumps(merged, ensure_ascii=False)
    return {"bindings": merged}

