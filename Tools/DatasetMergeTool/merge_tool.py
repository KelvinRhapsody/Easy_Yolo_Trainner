"""Merge local and external YOLO annotation datasets into a new dataset.

This tool never edits existing datasets. It only inserts one new dataset into
the local project's SQLite database and copies image files into that dataset.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import struct
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen

TOOL_DIR = Path(__file__).resolve().parent
DEFAULT_EXTERNAL_DIR = TOOL_DIR / "ExternalData"
SETTINGS_PATH = TOOL_DIR / "settings.json"
PALETTE = [
    "#e4572e",
    "#1f8a70",
    "#f0a202",
    "#3d5a80",
    "#7b2d8e",
    "#c44536",
    "#2a9d8f",
    "#5c4d7a",
    "#b08968",
    "#1d4e89",
    "#6a994e",
    "#9b2226",
]
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
NATIVE_TABLES = ("datasets", "label_classes", "folders", "images", "annotations")


class MergeError(Exception):
    """Raised when a merge cannot be completed safely."""


def new_id() -> str:
    return uuid.uuid4().hex[:16]


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ")


def load_settings() -> dict[str, str]:
    if not SETTINGS_PATH.exists():
        return {}
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_settings(payload: dict[str, str]) -> None:
    SETTINGS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def default_project_root() -> Path:
    env = os.environ.get("YOLO_PROJECT_ROOT", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    saved = load_settings().get("project_root", "").strip()
    if saved:
        path = Path(saved).expanduser()
        if path.exists():
            return path.resolve()
    project_root = TOOL_DIR.parent.parent
    candidates = [
        project_root,
        Path.cwd(),
        Path.cwd() / "Yolo_for_traning",
    ]
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.resolve() if candidate.exists() else candidate
        if resolved in seen:
            continue
        seen.add(resolved)
        if (resolved / "backend" / "app" / "main.py").exists() or (resolved / "backend" / "data" / "app.db").exists():
            return resolved
    return project_root.resolve()


def default_external_dir() -> Path:
    saved = load_settings().get("external_dir", "").strip()
    if saved:
        return Path(saved).expanduser().resolve()
    return DEFAULT_EXTERNAL_DIR.resolve()


def resolve_data_dir(project_root: Path) -> Path:
    root = Path(project_root).expanduser().resolve()
    env_data = os.environ.get("YOLO_DATA_DIR", "").strip()
    if env_data and Path(env_data).expanduser().exists() and root == default_project_root():
        return Path(env_data).expanduser().resolve()
    direct = root / "backend" / "data"
    if (direct / "app.db").exists() or direct.exists():
        return direct
    if (root / "app.db").exists() and (root / "datasets").exists():
        return root
    if (root / "data" / "app.db").exists():
        return root / "data"
    return direct


def local_backend_running(data_dir: Path | None = None) -> bool:
    try:
        with urlopen("http://127.0.0.1:8000/api/health", timeout=0.4) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
        return False
    if not isinstance(payload, dict):
        return False
    remote = str(payload.get("data_dir") or "")
    if data_dir and remote:
        try:
            return Path(remote).resolve() == data_dir.resolve()
        except OSError:
            return True
    return payload.get("app") == "yolo-semi-auto" or "data_dir" in payload


def snapshot_sqlite(data_dir: Path) -> tuple[tempfile.TemporaryDirectory[str], Path]:
    db_path = data_dir / "app.db"
    if not db_path.exists():
        raise MergeError(f"找不到数据库：{db_path}")
    tmp = tempfile.TemporaryDirectory(prefix="dataset-merge-")
    dest = Path(tmp.name) / "app.db"
    source = None
    target = None
    try:
        try:
            source = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=8)
        except sqlite3.Error:
            source = sqlite3.connect(str(db_path), timeout=8)
        target = sqlite3.connect(str(dest))
        source.backup(target)
        target.commit()
    except sqlite3.Error as exc:
        tmp.cleanup()
        raise MergeError(f"无法读取数据库 {db_path}：{exc}") from exc
    finally:
        if target is not None:
            target.close()
        if source is not None:
            source.close()
    return tmp, dest


def connect(db_path: Path, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        uri = db_path.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=8)
    else:
        conn = sqlite3.connect(str(db_path), timeout=8)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


def table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {str(row[0]) for row in rows}


def columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def row_get(row: sqlite3.Row | dict[str, Any], key: str, default: Any = None) -> Any:
    if isinstance(row, dict):
        return row.get(key, default)
    try:
        value = row[key]
    except (IndexError, KeyError):
        return default
    return default if value is None and default is not None else value


def source_key(kind: str, pack_id: str, dataset_id: str) -> str:
    return f"{kind}:{pack_id}:{dataset_id}"


def pack_id_for(path: Path) -> str:
    digest = hashlib.sha1(str(path.resolve()).encode("utf-8")).hexdigest()
    return digest[:12]


@dataclass
class DatasetRef:
    key: str
    kind: str
    origin: str
    pack_id: str
    pack_label: str
    data_dir: str
    dataset_id: str
    name: str
    description: str
    val_ratio: float
    class_names: list[str]
    folder_count: int
    image_count: int
    confirmed_count: int
    annotation_count: int
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "kind": self.kind,
            "origin": self.origin,
            "pack_id": self.pack_id,
            "pack_label": self.pack_label,
            "data_dir": self.data_dir,
            "dataset_id": self.dataset_id,
            "name": self.name,
            "description": self.description,
            "val_ratio": self.val_ratio,
            "class_names": self.class_names,
            "folder_count": self.folder_count,
            "image_count": self.image_count,
            "confirmed_count": self.confirmed_count,
            "annotation_count": self.annotation_count,
            "warnings": self.warnings,
        }


def _native_image_path(data_dir: Path, dataset_id: str, image_id: str, ext: str, location: str) -> Path:
    suffix = ext if str(ext).startswith(".") else f".{ext}"
    folder = "archive" if location == "archive" else "raw"
    return data_dir / "datasets" / dataset_id / folder / f"{image_id}{suffix}"


def inspect_native_dataset(
    conn: sqlite3.Connection,
    data_dir: Path,
    dataset: sqlite3.Row,
    origin: str,
    pack_id: str,
    pack_label: str,
) -> DatasetRef:
    dataset_id = str(dataset["id"])
    class_rows = conn.execute(
        "SELECT name FROM label_classes WHERE dataset_id=? ORDER BY yolo_index ASC, id ASC",
        (dataset_id,),
    ).fetchall()
    folder_count = conn.execute("SELECT COUNT(*) FROM folders WHERE dataset_id=?", (dataset_id,)).fetchone()[0]
    image_count = conn.execute("SELECT COUNT(*) FROM images WHERE dataset_id=?", (dataset_id,)).fetchone()[0]
    confirmed = conn.execute(
        "SELECT COUNT(*) FROM images WHERE dataset_id=? AND status='confirmed'",
        (dataset_id,),
    ).fetchone()[0]
    annotation_count = conn.execute(
        "SELECT COUNT(*) FROM annotations WHERE image_id IN (SELECT id FROM images WHERE dataset_id=?)",
        (dataset_id,),
    ).fetchone()[0]
    warnings: list[str] = []
    missing = 0
    image_cols = columns(conn, "images")
    location_sql = "location" if "location" in image_cols else "'raw'"
    for image in conn.execute(
        f"SELECT id, file_ext, {location_sql} AS location FROM images WHERE dataset_id=?",
        (dataset_id,),
    ):
        path = _native_image_path(data_dir, dataset_id, image["id"], image["file_ext"], image["location"] or "raw")
        if not path.exists():
            missing += 1
    if missing:
        warnings.append(f"{missing} 张图片档案缺失，合并时会跳过")
    kind = "local" if origin == "local" else "external"
    return DatasetRef(
        key=source_key(kind, pack_id, dataset_id),
        kind="native",
        origin=origin,
        pack_id=pack_id,
        pack_label=pack_label,
        data_dir=str(data_dir),
        dataset_id=dataset_id,
        name=str(dataset["name"]),
        description=str(row_get(dataset, "description", "") or ""),
        val_ratio=float(row_get(dataset, "val_ratio", 0.2) or 0.2),
        class_names=[str(row["name"]) for row in class_rows],
        folder_count=int(folder_count),
        image_count=int(image_count),
        confirmed_count=int(confirmed),
        annotation_count=int(annotation_count),
        warnings=warnings,
    )


def scan_native_pack(data_dir: Path, origin: str, pack_label: str) -> list[DatasetRef]:
    data_dir = data_dir.resolve()
    db_path = data_dir / "app.db"
    if not db_path.exists():
        return []
    tmp, snapshot = snapshot_sqlite(data_dir)
    try:
        conn = connect(snapshot, readonly=True)
        try:
            names = table_names(conn)
            missing = [name for name in NATIVE_TABLES if name not in names]
            if missing:
                raise MergeError(f"{data_dir} 缺少资料表：{', '.join(missing)}")
            pack_id = "local" if origin == "local" else pack_id_for(data_dir)
            rows = conn.execute("SELECT * FROM datasets ORDER BY created_at DESC").fetchall()
            return [
                inspect_native_dataset(conn, data_dir, row, origin, pack_id, pack_label)
                for row in rows
            ]
        finally:
            conn.close()
    finally:
        tmp.cleanup()


def parse_data_yaml(text: str) -> dict[str, Any]:
    payload: dict[str, Any] = {"names": []}
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
        index += 1
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        key = key.strip()
        value = value.strip().strip("'\"")
        if key in {"path", "train", "val", "test"}:
            payload[key] = value
            continue
        if key != "names":
            continue
        names: list[str] = []
        if value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            if inner:
                names = [item.strip().strip("'\"") for item in inner.split(",") if item.strip()]
        elif value:
            names = [value]
        else:
            mapping: dict[int, str] = {}
            while index < len(lines):
                nxt = lines[index]
                if nxt.strip() and not nxt.startswith((" ", "\t", "-")):
                    break
                item = nxt.strip()
                index += 1
                if not item or item.startswith("#"):
                    continue
                if item.startswith("- "):
                    names.append(item[2:].strip().strip("'\""))
                    continue
                if ":" in item:
                    left, right = item.split(":", 1)
                    try:
                        mapping[int(left.strip())] = right.strip().strip("'\"")
                    except ValueError:
                        names.append(right.strip().strip("'\""))
            if mapping:
                names = [mapping[key] for key in sorted(mapping)]
        payload["names"] = names
    return payload


def _iter_yolo_images(root: Path, yaml_data: dict[str, Any]) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    seen: set[Path] = set()
    splits = []
    for split in ("train", "val"):
        relative = yaml_data.get(split) or f"images/{split}"
        splits.append((root / str(relative), split))
    extra = root / "images"
    if extra.exists():
        splits.append((extra, "train"))
    for folder, split in splits:
        if not folder.exists():
            continue
        for path in sorted(folder.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in IMAGE_EXTS:
                continue
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            found.append((path, split))
    return found


def _label_for_image(image_path: Path, dataset_root: Path) -> Path | None:
    candidates = [
        image_path.with_suffix(".txt"),
        dataset_root / "labels" / image_path.parent.name / f"{image_path.stem}.txt",
    ]
    parts = list(image_path.parts)
    if "images" in parts:
        swapped = Path(*["labels" if part == "images" else part for part in parts]).with_suffix(".txt")
        candidates.append(swapped)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def image_size(path: Path) -> tuple[int, int]:
    try:
        from PIL import Image

        with Image.open(path) as image:
            return int(image.size[0]), int(image.size[1])
    except Exception:
        pass
    data = path.read_bytes()
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        width, height = struct.unpack(">II", data[16:24])
        return int(width), int(height)
    if data.startswith(b"BM") and len(data) >= 26:
        width, height = struct.unpack("<II", data[18:26])
        return int(width), int(height)
    if data.startswith(b"\xff\xd8"):
        offset = 2
        while offset + 9 < len(data):
            if data[offset] != 0xFF:
                break
            marker = data[offset + 1]
            if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
                height, width = struct.unpack(">HH", data[offset + 5 : offset + 9])
                return int(width), int(height)
            if marker in {0xD8, 0xD9}:
                offset += 2
                continue
            length = struct.unpack(">H", data[offset + 2 : offset + 4])[0]
            offset += 2 + length
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP" and len(data) >= 30:
        if data[12:16] == b"VP8X":
            width = 1 + int.from_bytes(data[24:27], "little")
            height = 1 + int.from_bytes(data[27:30], "little")
            return width, height
    return 0, 0


def inspect_yolo_dataset(root: Path, origin: str, pack_label: str) -> DatasetRef | None:
    yaml_path = root / "data.yaml"
    if not yaml_path.exists():
        yaml_path = root / "dataset.yaml"
    if not yaml_path.exists():
        return None
    yaml_data = parse_data_yaml(yaml_path.read_text(encoding="utf-8"))
    images = _iter_yolo_images(root, yaml_data)
    if not images:
        return None
    labeled = 0
    boxes = 0
    warnings: list[str] = []
    missing_size = 0
    for image_path, _split in images:
        width, height = image_size(image_path)
        if width < 2 or height < 2:
            missing_size += 1
        label = _label_for_image(image_path, root)
        if label and label.read_text(encoding="utf-8").strip():
            labeled += 1
            boxes += sum(1 for line in label.read_text(encoding="utf-8").splitlines() if line.strip())
    if missing_size:
        warnings.append(f"{missing_size} 张图片无法读取尺寸，合并时会跳过")
    names = [str(name) for name in yaml_data.get("names") or []]
    if not names:
        warnings.append("data.yaml 没有类别名称，将按标签编号生成 class_N")
    pack_id = pack_id_for(root)
    dataset_id = pack_id
    return DatasetRef(
        key=source_key("yolo", pack_id, dataset_id),
        kind="yolo",
        origin=origin,
        pack_id=pack_id,
        pack_label=pack_label,
        data_dir=str(root.resolve()),
        dataset_id=dataset_id,
        name=root.name,
        description=f"YOLO 目录：{root}",
        val_ratio=0.2,
        class_names=names,
        folder_count=1,
        image_count=len(images),
        confirmed_count=labeled,
        annotation_count=boxes,
        warnings=warnings,
    )


def _looks_like_native_data(path: Path) -> bool:
    return (path / "app.db").exists() and (path / "datasets").exists()


def discover_native_dirs(root: Path) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()

    def add(path: Path) -> None:
        resolved = path.resolve()
        if resolved in seen or not _looks_like_native_data(resolved):
            return
        seen.add(resolved)
        found.append(resolved)

    if not root.exists():
        return found
    add(root)
    add(root / "data")
    add(root / "backend" / "data")
    for dirpath, dirnames, filenames in os.walk(root):
        current = Path(dirpath)
        depth = len(current.relative_to(root).parts)
        if depth > 5:
            dirnames[:] = []
            continue
        dirnames[:] = [name for name in dirnames if name not in {".git", "node_modules", ".venv", "__pycache__", "runs"}]
        if "app.db" in filenames:
            add(current)
    return found


def discover_yolo_dirs(root: Path) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    if not root.exists():
        return found
    for dirpath, dirnames, filenames in os.walk(root):
        current = Path(dirpath)
        depth = len(current.relative_to(root).parts)
        if depth > 5:
            dirnames[:] = []
            continue
        dirnames[:] = [name for name in dirnames if name not in {".git", "node_modules", ".venv", "__pycache__", "runs"}]
        if "data.yaml" in filenames or "dataset.yaml" in filenames:
            resolved = current.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(resolved)
    return found


def scan_external(external_dir: Path) -> dict[str, Any]:
    external_dir = Path(external_dir).expanduser().resolve()
    datasets: list[DatasetRef] = []
    packs: list[dict[str, Any]] = []
    warnings: list[str] = []
    if not external_dir.exists():
        external_dir.mkdir(parents=True, exist_ok=True)
        warnings.append(f"已建立外部数据目录：{external_dir}")
    native_dirs = discover_native_dirs(external_dir)
    for data_dir in native_dirs:
        label = data_dir.name if data_dir == external_dir else str(data_dir.relative_to(external_dir))
        try:
            rows = scan_native_pack(data_dir, "external", f"ExternalData / {label}")
        except MergeError as exc:
            warnings.append(str(exc))
            continue
        packs.append({"kind": "native", "path": str(data_dir), "label": label, "dataset_count": len(rows)})
        datasets.extend(rows)
    native_roots = {path.resolve() for path in native_dirs}
    for yolo_dir in discover_yolo_dirs(external_dir):
        if any(native == yolo_dir or native in yolo_dir.parents for native in native_roots):
            continue
        try:
            relative = yolo_dir.relative_to(external_dir)
        except ValueError:
            relative = yolo_dir
        item = inspect_yolo_dataset(yolo_dir, "external", f"ExternalData / {relative}")
        if item is None:
            continue
        packs.append({"kind": "yolo", "path": str(yolo_dir), "label": str(relative), "dataset_count": 1})
        datasets.append(item)
    if not datasets:
        warnings.append("ExternalData 里还没有可识别的资料集。请放入对方的 backend/data，或 YOLO 的 images/labels/data.yaml。")
    return {
        "external_dir": str(external_dir),
        "packs": packs,
        "datasets": [item.to_dict() for item in datasets],
        "warnings": warnings,
    }


def scan_local(project_root: Path) -> dict[str, Any]:
    project_root = Path(project_root).expanduser().resolve()
    data_dir = resolve_data_dir(project_root)
    warnings: list[str] = []
    datasets: list[DatasetRef] = []
    if not (data_dir / "app.db").exists():
        warnings.append(f"本机项目还没有数据库：{data_dir / 'app.db'}。请先启动一次原项目。")
    else:
        datasets = scan_native_pack(data_dir, "local", "本机项目")
        if not datasets:
            warnings.append("本机项目里还没有资料集。")
    return {
        "project_root": str(project_root),
        "data_dir": str(data_dir),
        "backend_running": local_backend_running(data_dir),
        "datasets": [item.to_dict() for item in datasets],
        "warnings": warnings,
    }


def scan_all(project_root: Path | None = None, external_dir: Path | None = None) -> dict[str, Any]:
    project = Path(project_root) if project_root else default_project_root()
    external = Path(external_dir) if external_dir else default_external_dir()
    local = scan_local(project)
    remote = scan_external(external)
    return {
        "local": local,
        "external": remote,
        "datasets": local["datasets"] + remote["datasets"],
    }


def _index_scan(scan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["key"]: item for item in scan["datasets"]}


def _load_native_bundle(data_dir: Path, dataset_id: str) -> dict[str, Any]:
    tmp, snapshot = snapshot_sqlite(data_dir)
    conn = connect(snapshot, readonly=True)
    try:
        dataset = conn.execute("SELECT * FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        if dataset is None:
            raise MergeError(f"资料集不存在：{dataset_id}")
        classes = [dict(row) for row in conn.execute(
            "SELECT * FROM label_classes WHERE dataset_id=? ORDER BY yolo_index ASC, id ASC",
            (dataset_id,),
        )]
        folders = [dict(row) for row in conn.execute(
            "SELECT * FROM folders WHERE dataset_id=? ORDER BY created_at ASC",
            (dataset_id,),
        )]
        images = [dict(row) for row in conn.execute(
            "SELECT * FROM images WHERE dataset_id=? ORDER BY created_at ASC, frame_index ASC",
            (dataset_id,),
        )]
        image_ids = [row["id"] for row in images]
        annotations: list[dict[str, Any]] = []
        if image_ids:
            placeholders = ",".join("?" for _ in image_ids)
            annotations = [dict(row) for row in conn.execute(
                f"SELECT * FROM annotations WHERE image_id IN ({placeholders}) ORDER BY id ASC",
                image_ids,
            )]
        return {
            "tmp": tmp,
            "dataset": dict(dataset),
            "classes": classes,
            "folders": folders,
            "images": images,
            "annotations": annotations,
            "data_dir": data_dir,
        }
    except Exception:
        conn.close()
        tmp.cleanup()
        raise
    finally:
        conn.close()


def _close_bundle(bundle: dict[str, Any]) -> None:
    tmp = bundle.get("tmp")
    if tmp is not None:
        tmp.cleanup()


def _parse_points(raw: Any) -> list[list[float]]:
    if isinstance(raw, list):
        data = raw
    else:
        try:
            data = json.loads(raw or "[]")
        except (TypeError, json.JSONDecodeError):
            data = []
    points: list[list[float]] = []
    for item in data:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            points.append([float(item[0]), float(item[1])])
    return points


def _clamp_box(x_center: float, y_center: float, width: float, height: float) -> tuple[float, float, float, float]:
    width = min(max(float(width), 1e-6), 1.0)
    height = min(max(float(height), 1e-6), 1.0)
    x_center = min(max(float(x_center), width / 2), 1.0 - width / 2)
    y_center = min(max(float(y_center), height / 2), 1.0 - height / 2)
    return x_center, y_center, width, height


def _rect_from_yolo(cx: float, cy: float, width: float, height: float) -> tuple[float, float, float, float, list[list[float]]]:
    x_center, y_center, box_w, box_h = _clamp_box(cx, cy, width, height)
    points = [
        [x_center - box_w / 2, y_center - box_h / 2],
        [x_center + box_w / 2, y_center + box_h / 2],
    ]
    return x_center, y_center, box_w, box_h, points


def _ensure_points(shape: str, points: list[list[float]], box: tuple[float, float, float, float]) -> list[list[float]]:
    x_center, y_center, width, height = box
    if shape == "rect" and len(points) < 2:
        return [
            [x_center - width / 2, y_center - height / 2],
            [x_center + width / 2, y_center + height / 2],
        ]
    if shape == "point" and not points:
        return [[x_center, y_center]]
    return points


def _unique_folder_name(used: set[str], name: str) -> str:
    base = (name or "未命名文件夹").strip() or "未命名文件夹"
    candidate = base[:255]
    index = 2
    while candidate.lower() in used:
        suffix = f" ({index})"
        candidate = f"{base[: 255 - len(suffix)]}{suffix}"
        index += 1
    used.add(candidate.lower())
    return candidate


def _class_key(name: str) -> str:
    return name.strip().lower()


def build_preview(scan: dict[str, Any], keys: list[str], new_name: str) -> dict[str, Any]:
    catalog = _index_scan(scan)
    if not keys:
        raise MergeError("至少选择一个资料集")
    selected = []
    for key in keys:
        item = catalog.get(key)
        if item is None:
            raise MergeError(f"找不到资料集：{key}")
        selected.append(item)
    name = (new_name or "").strip()
    if not name:
        raise MergeError("请填写新资料集名称")
    if len(name) > 120:
        raise MergeError("资料集名称最多 120 个字")
    classes: list[dict[str, Any]] = []
    seen: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    for item in selected:
        warnings.extend(item.get("warnings") or [])
        for class_name in item.get("class_names") or []:
            key = _class_key(class_name)
            if not key:
                continue
            if key not in seen:
                entry = {
                    "name": class_name.strip(),
                    "from": [item["name"]],
                    "yolo_index": len(classes),
                }
                seen[key] = entry
                classes.append(entry)
            elif item["name"] not in seen[key]["from"]:
                seen[key]["from"].append(item["name"])
        if item["kind"] == "yolo" and not item.get("class_names"):
            warnings.append(f"{item['name']} 将按标签编号补齐类别名")
    if not classes:
        warnings.append("选中的资料集还没有类别。合并后需要在原项目里先建立类别才能继续标注。")
    return {
        "name": name,
        "selected": selected,
        "classes": classes,
        "image_count": sum(int(item["image_count"]) for item in selected),
        "confirmed_count": sum(int(item["confirmed_count"]) for item in selected),
        "annotation_count": sum(int(item["annotation_count"]) for item in selected),
        "folder_count": sum(int(item["folder_count"]) for item in selected),
        "warnings": warnings,
        "backend_running": bool(scan.get("local", {}).get("backend_running")),
    }


def _backup_local_db(data_dir: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = TOOL_DIR / "backups" / stamp
    backup_dir.mkdir(parents=True, exist_ok=True)
    for name in ("app.db", "app.db-wal", "app.db-shm"):
        src = data_dir / name
        if src.exists():
            shutil.copy2(src, backup_dir / name)
    return backup_dir


def _insert_dataset(conn: sqlite3.Connection, dataset_id: str, name: str, description: str, val_ratio: float) -> None:
    conn.execute(
        "INSERT INTO datasets (id, name, description, val_ratio, created_at) VALUES (?, ?, ?, ?, ?)",
        (dataset_id, name, description, val_ratio, utcnow()),
    )


def _insert_class(conn: sqlite3.Connection, dataset_id: str, name: str, color: str, yolo_index: int) -> int:
    cursor = conn.execute(
        "INSERT INTO label_classes (dataset_id, name, color, yolo_index) VALUES (?, ?, ?, ?)",
        (dataset_id, name, color, yolo_index),
    )
    return int(cursor.lastrowid)


def _copy_native_source(
    conn: sqlite3.Connection,
    bundle: dict[str, Any],
    new_dataset_id: str,
    class_ids: dict[str, int],
    used_folders: set[str],
    dest_root: Path,
    prefix: str,
) -> dict[str, int]:
    stats = {"images": 0, "annotations": 0, "folders": 0, "skipped": 0}
    folder_map: dict[str, str] = {}
    source_name = str(bundle["dataset"]["name"])
    for folder in bundle["folders"]:
        folder_id = new_id()
        archived = int(folder.get("archived") or 0)
        display = _unique_folder_name(used_folders, f"{prefix}{source_name} / {folder.get('name') or '未命名文件夹'}")
        conn.execute(
            """
            INSERT INTO folders (id, dataset_id, name, video_id, archived, archived_at, created_at)
            VALUES (?, ?, ?, NULL, ?, ?, ?)
            """,
            (
                folder_id,
                new_dataset_id,
                display,
                archived,
                folder.get("archived_at"),
                folder.get("created_at") or utcnow(),
            ),
        )
        folder_map[str(folder["id"])] = folder_id
        stats["folders"] += 1
    fallback_folder_id = None
    image_map: dict[str, str] = {}
    data_dir = Path(bundle["data_dir"])
    old_dataset_id = str(bundle["dataset"]["id"])
    (dest_root / "raw").mkdir(parents=True, exist_ok=True)
    (dest_root / "archive").mkdir(parents=True, exist_ok=True)
    for image in bundle["images"]:
        location = str(image.get("location") or "raw")
        src = _native_image_path(data_dir, old_dataset_id, str(image["id"]), str(image["file_ext"]), location)
        if not src.exists():
            stats["skipped"] += 1
            continue
        old_folder = image.get("folder_id")
        if old_folder and str(old_folder) in folder_map:
            folder_id = folder_map[str(old_folder)]
        else:
            if fallback_folder_id is None:
                fallback_folder_id = new_id()
                display = _unique_folder_name(used_folders, f"{prefix}{source_name} / 未分组")
                conn.execute(
                    """
                    INSERT INTO folders (id, dataset_id, name, video_id, archived, archived_at, created_at)
                    VALUES (?, ?, ?, NULL, 0, NULL, ?)
                    """,
                    (fallback_folder_id, new_dataset_id, display, utcnow()),
                )
                stats["folders"] += 1
            folder_id = fallback_folder_id
        image_id = new_id()
        ext = str(image["file_ext"] if str(image["file_ext"]).startswith(".") else f".{image['file_ext']}")
        dest = dest_root / ("archive" if location == "archive" else "raw") / f"{image_id}{ext}"
        shutil.copy2(src, dest)
        conn.execute(
            """
            INSERT INTO images (
                id, dataset_id, folder_id, location, file_ext, original_name, width, height,
                split, status, source, video_id, frame_index, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (
                image_id,
                new_dataset_id,
                folder_id,
                "archive" if location == "archive" else "raw",
                ext,
                image.get("original_name") or src.name,
                int(image["width"]),
                int(image["height"]),
                image.get("split") or "",
                image.get("status") or "unlabeled",
                image.get("source") or "upload",
                image.get("frame_index"),
                image.get("created_at") or utcnow(),
            ),
        )
        image_map[str(image["id"])] = image_id
        stats["images"] += 1
    class_lookup = {int(row["id"]): str(row["name"]) for row in bundle["classes"]}
    for ann in bundle["annotations"]:
        new_image_id = image_map.get(str(ann["image_id"]))
        if not new_image_id:
            continue
        class_name = class_lookup.get(int(ann["class_id"]))
        if not class_name:
            continue
        new_class_id = class_ids.get(_class_key(class_name))
        if new_class_id is None:
            continue
        shape = str(ann.get("shape") or "rect")
        box = (
            float(ann["x_center"]),
            float(ann["y_center"]),
            float(ann["width"]),
            float(ann["height"]),
        )
        points = _ensure_points(shape, _parse_points(ann.get("points_json")), box)
        conn.execute(
            """
            INSERT INTO annotations (
                image_id, class_id, x_center, y_center, width, height, shape, points_json, source, confidence
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_image_id,
                new_class_id,
                box[0],
                box[1],
                box[2],
                box[3],
                shape,
                json.dumps(points),
                ann.get("source") or "manual",
                ann.get("confidence"),
            ),
        )
        stats["annotations"] += 1
    return stats


def _copy_yolo_source(
    conn: sqlite3.Connection,
    item: dict[str, Any],
    new_dataset_id: str,
    class_ids: dict[str, int],
    used_folders: set[str],
    dest_root: Path,
    prefix: str,
) -> dict[str, int]:
    stats = {"images": 0, "annotations": 0, "folders": 0, "skipped": 0}
    root = Path(item["data_dir"])
    yaml_path = root / "data.yaml"
    if not yaml_path.exists():
        yaml_path = root / "dataset.yaml"
    yaml_data = parse_data_yaml(yaml_path.read_text(encoding="utf-8"))
    names = [str(name) for name in yaml_data.get("names") or item.get("class_names") or []]
    folder_id = new_id()
    display = _unique_folder_name(used_folders, f"{prefix}{item['name']} / YOLO")
    conn.execute(
        """
        INSERT INTO folders (id, dataset_id, name, video_id, archived, archived_at, created_at)
        VALUES (?, ?, ?, NULL, 0, NULL, ?)
        """,
        (folder_id, new_dataset_id, display, utcnow()),
    )
    stats["folders"] += 1
    (dest_root / "raw").mkdir(parents=True, exist_ok=True)
    max_index = -1
    pending_boxes: list[tuple[str, int, tuple[float, float, float, float, list[list[float]]]]] = []
    for image_path, _split in _iter_yolo_images(root, yaml_data):
        width, height = image_size(image_path)
        if width < 2 or height < 2:
            stats["skipped"] += 1
            continue
        image_id = new_id()
        ext = image_path.suffix.lower()
        dest = dest_root / "raw" / f"{image_id}{ext}"
        shutil.copy2(image_path, dest)
        label = _label_for_image(image_path, root)
        lines = []
        if label:
            lines = [line.strip() for line in label.read_text(encoding="utf-8").splitlines() if line.strip()]
        status = "confirmed" if lines else "unlabeled"
        conn.execute(
            """
            INSERT INTO images (
                id, dataset_id, folder_id, location, file_ext, original_name, width, height,
                split, status, source, video_id, frame_index, created_at
            ) VALUES (?, ?, ?, 'raw', ?, ?, ?, ?, '', ?, 'upload', NULL, NULL, ?)
            """,
            (image_id, new_dataset_id, folder_id, ext, image_path.name, width, height, status, utcnow()),
        )
        stats["images"] += 1
        for line in lines:
            parts = line.split()
            if len(parts) < 5:
                continue
            try:
                class_index = int(float(parts[0]))
                cx, cy, box_w, box_h = (float(parts[1]), float(parts[2]), float(parts[3]), float(parts[4]))
            except ValueError:
                continue
            max_index = max(max_index, class_index)
            pending_boxes.append((image_id, class_index, _rect_from_yolo(cx, cy, box_w, box_h)))
    while len(names) <= max_index:
        names.append(f"class_{len(names)}")
        key = _class_key(names[-1])
        if key not in class_ids:
            color = PALETTE[len(class_ids) % len(PALETTE)]
            class_ids[key] = _insert_class(conn, new_dataset_id, names[-1], color, len(class_ids))
    for image_id, class_index, box in pending_boxes:
        if class_index < 0 or class_index >= len(names):
            continue
        class_id = class_ids.get(_class_key(names[class_index]))
        if class_id is None:
            continue
        conn.execute(
            """
            INSERT INTO annotations (
                image_id, class_id, x_center, y_center, width, height, shape, points_json, source, confidence
            ) VALUES (?, ?, ?, ?, ?, ?, 'rect', ?, 'manual', NULL)
            """,
            (image_id, class_id, box[0], box[1], box[2], box[3], json.dumps(box[4])),
        )
        stats["annotations"] += 1
    return stats


def merge_datasets(
    keys: list[str],
    new_name: str,
    description: str = "",
    project_root: Path | None = None,
    external_dir: Path | None = None,
    allow_running: bool = False,
) -> dict[str, Any]:
    scan = scan_all(project_root, external_dir)
    preview = build_preview(scan, keys, new_name)
    local = scan["local"]
    data_dir = Path(local["data_dir"])
    db_path = data_dir / "app.db"
    if not db_path.exists():
        raise MergeError("本机项目数据库不存在，请先启动一次原项目")
    if local_backend_running(data_dir) and not allow_running:
        raise MergeError("原项目后端仍在运行。请先关掉后端窗口，再执行合并，避免数据库写坏。")

    catalog = _index_scan(scan)
    selected = [catalog[key] for key in keys]
    new_dataset_id = new_id()
    dest_root = data_dir / "datasets" / new_dataset_id
    backup_dir = _backup_local_db(data_dir)
    conn = connect(db_path, readonly=False)
    bundles: list[dict[str, Any]] = []
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing_names = {
            str(row[0]).strip().lower()
            for row in conn.execute("SELECT name FROM datasets").fetchall()
        }
        if new_name.strip().lower() in existing_names:
            raise MergeError(f"本机已有同名资料集「{new_name.strip()}」，请换一个名称")
        ratios = [float(item.get("val_ratio") or 0.2) for item in selected]
        val_ratio = ratios[0] if ratios else 0.2
        source_lines = [f"{item['pack_label']} / {item['name']}" for item in selected]
        merged_description = (description or "").strip() or ("合并自：" + "；".join(source_lines))
        _insert_dataset(conn, new_dataset_id, new_name.strip(), merged_description[:2000], val_ratio)

        class_ids: dict[str, int] = {}
        class_colors: dict[str, str] = {}
        for item in selected:
            if item["kind"] != "native":
                for index, class_name in enumerate(item.get("class_names") or []):
                    key = _class_key(class_name)
                    if key and key not in class_colors:
                        class_colors[key] = PALETTE[index % len(PALETTE)]
                continue
            bundle = _load_native_bundle(Path(item["data_dir"]), item["dataset_id"])
            bundles.append(bundle)
            for row in bundle["classes"]:
                key = _class_key(str(row["name"]))
                if key and key not in class_colors:
                    class_colors[key] = str(row.get("color") or PALETTE[len(class_colors) % len(PALETTE)])

        ordered_classes: list[str] = []
        seen_classes: set[str] = set()
        for item in selected:
            names = list(item.get("class_names") or [])
            if item["kind"] == "native":
                bundle = next(entry for entry in bundles if entry["dataset"]["id"] == item["dataset_id"] and str(entry["data_dir"]) == item["data_dir"])
                names = [str(row["name"]) for row in bundle["classes"]]
            for class_name in names:
                key = _class_key(class_name)
                if not key or key in seen_classes:
                    continue
                seen_classes.add(key)
                ordered_classes.append(class_name.strip())
        for index, class_name in enumerate(ordered_classes):
            key = _class_key(class_name)
            color = class_colors.get(key) or PALETTE[index % len(PALETTE)]
            class_ids[key] = _insert_class(conn, new_dataset_id, class_name, color, index)

        used_folders: set[str] = set()
        totals = {"images": 0, "annotations": 0, "folders": 0, "skipped": 0}
        native_bundles = {
            (str(bundle["data_dir"]), str(bundle["dataset"]["id"])): bundle
            for bundle in bundles
        }
        for item in selected:
            prefix = ""
            if item["kind"] == "native":
                bundle = native_bundles[(item["data_dir"], item["dataset_id"])]
                stats = _copy_native_source(conn, bundle, new_dataset_id, class_ids, used_folders, dest_root, prefix)
            else:
                stats = _copy_yolo_source(conn, item, new_dataset_id, class_ids, used_folders, dest_root, prefix)
            for key, value in stats.items():
                totals[key] += value
        if totals["images"] < 1:
            raise MergeError("选中的资料集没有可复制的图片档案")
        conn.commit()
    except Exception:
        conn.rollback()
        if dest_root.exists():
            shutil.rmtree(dest_root, ignore_errors=True)
        raise
    finally:
        conn.close()
        for bundle in bundles:
            _close_bundle(bundle)

    return {
        "ok": True,
        "dataset_id": new_dataset_id,
        "name": new_name.strip(),
        "data_dir": str(data_dir),
        "dataset_dir": str(dest_root),
        "backup_dir": str(backup_dir),
        "classes": ordered_classes,
        "stats": totals,
        "preview": preview,
        "message": f"已建立新资料集「{new_name.strip()}」。请重新启动原项目后，在首页打开它继续标注。",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="合并本机与外部标注资料集，生成一个新的资料集")
    parser.add_argument("--project", default="", help="原项目根目录，默认使用 Tools 所在的项目根目录")
    parser.add_argument("--external", default="", help="ExternalData 目录")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("scan", help="扫描本机与 ExternalData 中的资料集")
    preview = sub.add_parser("preview", help="预览合并结果")
    preview.add_argument("--name", required=True)
    preview.add_argument("--select", action="append", default=[], help="资料集 key，可重复")
    merge = sub.add_parser("merge", help="执行合并并写入新资料集")
    merge.add_argument("--name", required=True)
    merge.add_argument("--description", default="")
    merge.add_argument("--select", action="append", default=[], help="资料集 key，可重复")
    merge.add_argument("--allow-running", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    project = Path(args.project) if args.project else None
    external = Path(args.external) if args.external else None
    try:
        if args.command in (None, "scan"):
            result = scan_all(project, external)
        elif args.command == "preview":
            result = build_preview(scan_all(project, external), args.select, args.name)
        elif args.command == "merge":
            result = merge_datasets(
                args.select,
                args.name,
                args.description,
                project,
                external,
                allow_running=args.allow_running,
            )
        else:
            parser.print_help()
            return 1
    except MergeError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
