"""背景训练线程：整理 YOLO 资料集、呼叫 Ultralytics、复制 best.pt 并汇出 ONNX。"""

from __future__ import annotations

import json
import logging
import shutil
import traceback
from pathlib import Path

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import TrainRun
from app.services.paths import export_dir, run_dir
from app.services.workers import is_cancelled
from app.services.yolo_dataset import materialize_dataset
from app.utils import utcnow

logger = logging.getLogger(__name__)


def execute_train(run_id: str) -> None:
    db: Session | None = SessionLocal()
    try:
        run = db.get(TrainRun, run_id)
        if run is None:
            return
        if is_cancelled(run_id):
            _finish_cancel(db, run)
            return
        run.status = "running"
        run.started_at = utcnow()
        _log(db, run, f"开始训练 {run.base_model}，版本 v{run.version}")
        if is_cancelled(run_id):
            _finish_cancel(db, run)
            return
        try:
            try:
                chosen = json.loads(run.folder_ids_json or "[]")
            except json.JSONDecodeError:
                chosen = []
            if not chosen and run.folder_id:
                chosen = [run.folder_id]
            prepared = materialize_dataset(db, run.dataset_id, _val_ratio(db, run.dataset_id), chosen or None)
        except Exception as exc:
            _fail(db, run, str(exc))
            return
        run.class_ids_json = json.dumps(prepared.class_ids)
        _log(db, run, f"资料集已整理：train {prepared.train_count} / val {prepared.val_count}，类别 {prepared.class_names}")
        for warning in prepared.warnings:
            _log(db, run, warning)
        snapshot = {
            "base_model": run.base_model,
            "epochs": run.epochs,
            "imgsz": run.imgsz,
            "batch": run.batch,
            "device": run.device,
            "patience": run.patience,
            "dataset_id": run.dataset_id,
        }
        yaml_path = prepared.yaml_path
        db.commit()
        db.close()
        db = None

        try:
            from ultralytics import YOLO
        except ImportError:
            db = SessionLocal()
            failed = db.get(TrainRun, run_id)
            if failed is not None:
                _fail(db, failed, "未安装 ultralytics。请在 backend 执行 pip install -r requirements.txt 后重试。")
            return

        if is_cancelled(run_id):
            db = SessionLocal()
            cancelled = db.get(TrainRun, run_id)
            if cancelled is not None:
                _finish_cancel(db, cancelled)
            return

        model = YOLO(snapshot["base_model"])
        project = run_dir(snapshot["dataset_id"], run_id).parent
        project.mkdir(parents=True, exist_ok=True)

        def on_epoch(trainer) -> None:
            try:
                _on_epoch(run_id, trainer)
            except Exception:
                logger.exception("记录 epoch 失败")

        model.add_callback("on_train_epoch_end", on_epoch)
        kwargs = {
            "data": yaml_path,
            "epochs": snapshot["epochs"],
            "imgsz": snapshot["imgsz"],
            "batch": snapshot["batch"],
            "project": str(project),
            "name": run_id,
            "exist_ok": True,
            "workers": 0,
            "plots": False,
            "seed": 0,
            "patience": snapshot["patience"],
            "verbose": False,
        }
        if snapshot["device"] and snapshot["device"] != "auto":
            kwargs["device"] = snapshot["device"]
        model.train(**kwargs)

        db = SessionLocal()
        run = db.get(TrainRun, run_id)
        if run is None:
            return
        if is_cancelled(run_id):
            _finish_cancel(db, run)
            return

        best = project / run.id / "weights" / "best.pt"
        if not best.exists():
            best = project / run.id / "weights" / "last.pt"
        if not best.exists():
            _fail(db, run, "训练结束，但没有找到 best.pt 或 last.pt")
            return
        out_dir = export_dir(run.id)
        out_dir.mkdir(parents=True, exist_ok=True)
        weights = out_dir / "best.pt"
        shutil.copy2(best, weights)
        run.weights_path = str(weights)
        _log(db, run, f"权重复制到 {weights}")
        _export_onnx(db, run, weights)
        run.status = "succeeded"
        run.finished_at = utcnow()
        _log(db, run, "训练完成")
        db.commit()
    except Exception as exc:
        logger.exception("训练失败")
        if db is not None:
            try:
                db.rollback()
            except Exception:
                db.close()
                db = None
        if db is None:
            db = SessionLocal()
        run = db.get(TrainRun, run_id)
        if run is not None and run.status not in ("succeeded", "cancelled", "failed"):
            detail = f"{exc}\n{traceback.format_exc(limit=4)}"
            _fail(db, run, detail[-4000:])
    finally:
        if db is not None:
            db.close()


def export_onnx(run_id: str) -> None:
    db = SessionLocal()
    try:
        run = db.get(TrainRun, run_id)
        if run is None:
            return
        if not run.weights_path or not Path(run.weights_path).exists():
            raise ValueError("找不到 .pt 权重，无法汇出 ONNX")
        _export_onnx(db, run, Path(run.weights_path))
        db.commit()
    finally:
        db.close()


def _export_onnx(db: Session, run: TrainRun, weights: Path) -> None:
    try:
        from ultralytics import YOLO
    except ImportError as exc:
        run.error = "未安装 ultralytics，无法汇出 ONNX"
        _log(db, run, run.error)
        raise RuntimeError(run.error) from exc
    try:
        exported = YOLO(str(weights)).export(format="onnx", imgsz=run.imgsz, opset=12)
    except Exception as exc:
        run.error = f"ONNX 汇出失败：{exc}"
        _log(db, run, run.error)
        db.commit()
        return
    onnx_path = Path(str(exported))
    if not onnx_path.exists():
        candidate = weights.with_suffix(".onnx")
        onnx_path = candidate if candidate.exists() else onnx_path
    target = export_dir(run.id) / "best.onnx"
    if onnx_path.exists() and onnx_path.resolve() != target.resolve():
        shutil.copy2(onnx_path, target)
    elif onnx_path.exists():
        target = onnx_path
    if target.exists():
        run.onnx_path = str(target)
        run.error = ""
        _log(db, run, f"ONNX 已汇出 {target}")
        db.commit()
    else:
        run.error = "ONNX 汇出未产生档案"
        _log(db, run, run.error)
        db.commit()


def _on_epoch(run_id: str, trainer) -> None:
    if is_cancelled(run_id):
        trainer.stop = True
        return
    db = SessionLocal()
    try:
        run = db.get(TrainRun, run_id)
        if run is None:
            return
        epoch = int(getattr(trainer, "epoch", 0)) + 1
        run.current_epoch = epoch
        metrics = _metrics_from_trainer(trainer)
        if metrics:
            run.metrics_json = json.dumps(metrics, ensure_ascii=False)
            for key, value in metrics.items():
                if "mAP50" in key and "95" not in key:
                    if run.best_map50 is None or value > run.best_map50:
                        run.best_map50 = value
        _log(db, run, f"epoch {epoch}/{run.epochs} {json.dumps(metrics, ensure_ascii=False) if metrics else ''}")
        db.commit()
    finally:
        db.close()


def _metrics_from_trainer(trainer) -> dict[str, float]:
    raw = getattr(trainer, "metrics", None)
    if not isinstance(raw, dict) or not raw:
        validator = getattr(trainer, "validator", None)
        metrics_obj = getattr(validator, "metrics", None)
        raw = getattr(metrics_obj, "results_dict", None)
    return _numify(raw)


def _numify(raw) -> dict[str, float]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, float] = {}
    for key, value in raw.items():
        try:
            if hasattr(value, "item"):
                value = value.item()
            out[str(key)] = float(value)
        except (TypeError, ValueError):
            continue
    return out


def _val_ratio(db: Session, dataset_id: str) -> float:
    from app.models import Dataset

    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise ValueError("资料集不存在")
    return dataset.val_ratio


def _log(db: Session, run: TrainRun, line: str) -> None:
    run.log = ((run.log or "") + line.rstrip() + "\n")[-20000:]
    db.commit()


def _fail(db: Session, run: TrainRun, message: str) -> None:
    run.status = "failed"
    run.error = message[:4000]
    run.finished_at = utcnow()
    run.log = ((run.log or "") + "失败：" + run.error + "\n")[-20000:]
    db.commit()


def _finish_cancel(db: Session, run: TrainRun) -> None:
    run.status = "cancelled"
    run.error = ""
    run.finished_at = utcnow()
    run.log = ((run.log or "") + "训练已停止\n")[-20000:]
    db.commit()
