from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from merge_tool import MergeError, merge_datasets, scan_all

PNG_2X2 = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000002000000020802000000fdd49a73"
    "0000001349444154789c63f8cfc0f09f018cff333000001fee03fd351b00330000"
    "000049454e44ae426082"
)

SCHEMA = """
CREATE TABLE datasets (
    id VARCHAR(16) PRIMARY KEY,
    name VARCHAR(120) NOT NULL,
    description TEXT NOT NULL,
    val_ratio FLOAT NOT NULL,
    created_at DATETIME NOT NULL
);
CREATE TABLE label_classes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id VARCHAR(16) NOT NULL,
    name VARCHAR(80) NOT NULL,
    color VARCHAR(16) NOT NULL,
    yolo_index INTEGER NOT NULL
);
CREATE TABLE folders (
    id VARCHAR(16) PRIMARY KEY,
    dataset_id VARCHAR(16) NOT NULL,
    name VARCHAR(255) NOT NULL,
    video_id VARCHAR(16),
    archived INTEGER DEFAULT 0,
    archived_at DATETIME,
    created_at DATETIME NOT NULL
);
CREATE TABLE images (
    id VARCHAR(16) PRIMARY KEY,
    dataset_id VARCHAR(16) NOT NULL,
    folder_id VARCHAR(16),
    location VARCHAR(16) DEFAULT 'raw',
    file_ext VARCHAR(8) NOT NULL,
    original_name VARCHAR(255) NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    split VARCHAR(16) NOT NULL,
    status VARCHAR(16) NOT NULL,
    source VARCHAR(16) NOT NULL,
    video_id VARCHAR(16),
    frame_index INTEGER,
    created_at DATETIME NOT NULL
);
CREATE TABLE annotations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    image_id VARCHAR(16) NOT NULL,
    class_id INTEGER NOT NULL,
    x_center FLOAT NOT NULL,
    y_center FLOAT NOT NULL,
    width FLOAT NOT NULL,
    height FLOAT NOT NULL,
    shape VARCHAR(16) DEFAULT 'rect',
    points_json TEXT DEFAULT '[]',
    source VARCHAR(16) NOT NULL,
    confidence FLOAT
);
"""


def write_png(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(PNG_2X2)


def make_project(root: Path) -> Path:
    data_dir = root / "backend" / "data"
    data_dir.mkdir(parents=True)
    (root / "backend" / "app").mkdir(parents=True)
    (root / "backend" / "app" / "main.py").write_text("# stub\n", encoding="utf-8")
    conn = sqlite3.connect(data_dir / "app.db")
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()
    return data_dir


def add_native_dataset(
    data_dir: Path,
    dataset_id: str,
    name: str,
    class_name: str,
    image_id: str,
    folder_id: str,
    status: str = "confirmed",
    location: str = "raw",
    shape: str = "rect",
) -> None:
    conn = sqlite3.connect(data_dir / "app.db")
    conn.execute(
        "INSERT INTO datasets (id, name, description, val_ratio, created_at) VALUES (?, ?, '', 0.2, '2026-12-01 00:00:00')",
        (dataset_id, name),
    )
    conn.execute(
        "INSERT INTO label_classes (dataset_id, name, color, yolo_index) VALUES (?, ?, '#e4572e', 0)",
        (dataset_id, class_name),
    )
    class_id = conn.execute("SELECT id FROM label_classes WHERE dataset_id=?", (dataset_id,)).fetchone()[0]
    conn.execute(
        "INSERT INTO folders (id, dataset_id, name, video_id, archived, created_at) VALUES (?, ?, 'clip-a', NULL, ?, '2026-12-01 00:00:00')",
        (folder_id, dataset_id, 1 if location == "archive" else 0),
    )
    conn.execute(
        """
        INSERT INTO images (
            id, dataset_id, folder_id, location, file_ext, original_name, width, height,
            split, status, source, video_id, frame_index, created_at
        ) VALUES (?, ?, ?, ?, '.png', 'frame.png', 2, 2, '', ?, 'upload', NULL, 0, '2026-12-01 00:00:00')
        """,
        (image_id, dataset_id, folder_id, location, status),
    )
    points = [[0.1, 0.1], [0.4, 0.5]] if shape == "rect" else [[0.2, 0.2], [0.5, 0.2], [0.4, 0.6]]
    conn.execute(
        """
        INSERT INTO annotations (
            image_id, class_id, x_center, y_center, width, height, shape, points_json, source, confidence
        ) VALUES (?, ?, 0.25, 0.3, 0.3, 0.4, ?, ?, 'manual', NULL)
        """,
        (image_id, class_id, shape, json.dumps(points)),
    )
    conn.commit()
    conn.close()
    write_png(data_dir / "datasets" / dataset_id / location / f"{image_id}.png")


class MergeToolTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = self.root / "local-project"
        self.external = self.root / "ExternalData"
        self.local_data = make_project(self.project)
        add_native_dataset(self.local_data, "localdataset0001", "本机车辆", "car", "localimage000001", "localfolder00001")
        remote_data = self.external / "partner" / "backend" / "data"
        remote_data.mkdir(parents=True)
        conn = sqlite3.connect(remote_data / "app.db")
        conn.executescript(SCHEMA)
        conn.commit()
        conn.close()
        add_native_dataset(
            remote_data,
            "extdataset000001",
            "对方车辆",
            "Car",
            "extimage00000001",
            "extfolder0000001",
            location="archive",
            shape="polygon",
        )
        yolo = self.external / "yolo-pack"
        write_png(yolo / "images" / "train" / "a.png")
        (yolo / "labels" / "train").mkdir(parents=True)
        (yolo / "labels" / "train" / "a.txt").write_text("0 0.5 0.5 0.2 0.2\n", encoding="utf-8")
        (yolo / "data.yaml").write_text("train: images/train\nval: images/val\nnames:\n- car\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_scan_finds_local_external_and_yolo(self) -> None:
        scan = scan_all(self.project, self.external)
        names = {(item["origin"], item["name"], item["kind"]) for item in scan["datasets"]}
        self.assertIn(("local", "本机车辆", "native"), names)
        self.assertIn(("external", "对方车辆", "native"), names)
        self.assertTrue(any(item["kind"] == "yolo" for item in scan["datasets"]))

    def test_merge_creates_new_dataset_and_keeps_originals(self) -> None:
        scan = scan_all(self.project, self.external)
        keys = [item["key"] for item in scan["datasets"] if item["kind"] == "native"]
        result = merge_datasets(keys, "合并车辆", project_root=self.project, external_dir=self.external)
        self.assertTrue(result["ok"])
        new_id = result["dataset_id"]

        conn = sqlite3.connect(self.local_data / "app.db")
        conn.row_factory = sqlite3.Row
        datasets = {row["id"]: row["name"] for row in conn.execute("SELECT id, name FROM datasets")}
        self.assertEqual(datasets["localdataset0001"], "本机车辆")
        self.assertEqual(datasets[new_id], "合并车辆")
        self.assertEqual(len(datasets), 2)

        original_images = conn.execute("SELECT COUNT(*) FROM images WHERE dataset_id='localdataset0001'").fetchone()[0]
        self.assertEqual(original_images, 1)
        merged_images = list(conn.execute("SELECT * FROM images WHERE dataset_id=?", (new_id,)))
        self.assertEqual(len(merged_images), 2)
        self.assertTrue(all(row["id"] not in {"localimage000001", "extimage00000001"} for row in merged_images))
        self.assertEqual({row["status"] for row in merged_images}, {"confirmed"})

        classes = list(conn.execute("SELECT name, yolo_index FROM label_classes WHERE dataset_id=? ORDER BY yolo_index", (new_id,)))
        self.assertEqual([row["name"] for row in classes], ["car"])

        annotations = list(conn.execute(
            "SELECT shape, points_json FROM annotations WHERE image_id IN (SELECT id FROM images WHERE dataset_id=?)",
            (new_id,),
        ))
        self.assertEqual(len(annotations), 2)
        self.assertEqual({row["shape"] for row in annotations}, {"rect", "polygon"})
        for row in merged_images:
            folder = "archive" if row["location"] == "archive" else "raw"
            path = self.local_data / "datasets" / new_id / folder / f"{row['id']}{row['file_ext']}"
            self.assertTrue(path.exists(), path)
        original_file = self.local_data / "datasets" / "localdataset0001" / "raw" / "localimage000001.png"
        self.assertTrue(original_file.exists())
        conn.close()

        remote_conn = sqlite3.connect(self.external / "partner" / "backend" / "data" / "app.db")
        remote_count = remote_conn.execute("SELECT COUNT(*) FROM datasets").fetchone()[0]
        remote_conn.close()
        self.assertEqual(remote_count, 1)

    def test_merge_requires_selection_and_unique_name(self) -> None:
        with self.assertRaises(MergeError):
            merge_datasets([], "合并车辆", project_root=self.project, external_dir=self.external)
        scan = scan_all(self.project, self.external)
        local_key = next(item["key"] for item in scan["datasets"] if item["origin"] == "local")
        with self.assertRaises(MergeError):
            merge_datasets([local_key], "本机车辆", project_root=self.project, external_dir=self.external)

    def test_yolo_pack_can_join_native_dataset(self) -> None:
        scan = scan_all(self.project, self.external)
        keys = [
            item["key"]
            for item in scan["datasets"]
            if item["origin"] == "local" or item["kind"] == "yolo"
        ]
        result = merge_datasets(keys, "本地加YOLO", project_root=self.project, external_dir=self.external)
        conn = sqlite3.connect(self.local_data / "app.db")
        count = conn.execute("SELECT COUNT(*) FROM images WHERE dataset_id=?", (result["dataset_id"],)).fetchone()[0]
        confirmed = conn.execute(
            "SELECT COUNT(*) FROM images WHERE dataset_id=? AND status='confirmed'",
            (result["dataset_id"],),
        ).fetchone()[0]
        conn.close()
        self.assertEqual(count, 2)
        self.assertEqual(confirmed, 2)


if __name__ == "__main__":
    unittest.main()
