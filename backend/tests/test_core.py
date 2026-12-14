import io
import os
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="yolo-platform-"))
os.environ["YOLO_DATA_DIR"] = str(TMP)

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app.services.video import extract_frames


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_health(client: TestClient):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert "modules" in body


def test_dataset_annotation_and_yolo_export(client: TestClient):
    created = client.post("/api/datasets", json={"name": "工地", "description": "demo", "val_ratio": 0.2})
    assert created.status_code == 200
    dataset_id = created.json()["id"]

    rejected = client.post(
        f"/api/datasets/{dataset_id}/train",
        json={"base_model": "yolo11n.pt", "epochs": 1, "imgsz": 640, "batch": 2, "device": "cpu"},
    )
    assert rejected.status_code == 400

    first = client.post(f"/api/datasets/{dataset_id}/classes", json={"name": "安全帽"})
    second = client.post(f"/api/datasets/{dataset_id}/classes", json={"name": "反光衣"})
    assert first.status_code == 200
    assert second.status_code == 200
    duplicate = client.post(f"/api/datasets/{dataset_id}/classes", json={"name": "安全帽"})
    assert duplicate.status_code == 400
    vest_id = second.json()["id"]

    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), (180, 90, 40)).save(buffer, format="PNG")
    uploaded = client.post(
        f"/api/datasets/{dataset_id}/images",
        files=[("files", ("site.png", buffer.getvalue(), "image/png"))],
    )
    assert uploaded.status_code == 200, uploaded.text
    image = uploaded.json()["items"][0]
    assert image["width"] == 40
    assert image["height"] == 30
    assert image["status"] == "unlabeled"

    saved = client.put(
        f"/api/images/{image['id']}/annotations",
        json={
            "confirm": True,
            "boxes": [
                {
                    "class_id": vest_id,
                    "x_center": 0.5,
                    "y_center": 0.4,
                    "width": 0.2,
                    "height": 0.3,
                    "source": "manual",
                }
            ],
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()[0]["class_id"] == vest_id
    assert client.get(f"/api/images/{image['id']}").json()["status"] == "confirmed"

    removed = client.delete(f"/api/classes/{first.json()['id']}")
    assert removed.status_code == 200

    exported = client.post(f"/api/datasets/{dataset_id}/materialize")
    assert exported.status_code == 200, exported.text
    payload = exported.json()
    assert payload["class_names"] == ["反光衣"]
    label = Path(payload["root"]) / "labels" / "train" / f"{image['id']}.txt"
    assert label.read_text(encoding="utf-8").strip() == "0 0.500000 0.400000 0.200000 0.300000"
    assert (Path(payload["root"]) / "labels" / "val" / f"{image['id']}.txt").exists()

    bad_model = client.post(
        f"/api/datasets/{dataset_id}/train",
        json={"base_model": "not-a-model.pt", "epochs": 1, "imgsz": 640, "batch": 2, "device": "cpu"},
    )
    assert bad_model.status_code == 400


def test_frame_extraction_fps_and_scene():
    cv2 = pytest.importorskip("cv2")
    import numpy as np

    fps_path = TMP / "fps.avi"
    writer = cv2.VideoWriter(str(fps_path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 48))
    if not writer.isOpened():
        pytest.skip("OpenCV 无法写出 AVI")
    for index in range(10):
        frame = np.zeros((48, 64, 3), dtype=np.uint8)
        frame[:, :] = (index * 15, 30, 70)
        writer.write(frame)
    writer.release()

    fps_frames, decoder, _warning = extract_frames(fps_path, TMP / "fps-out", "fps", 5, 0.18, 20)
    assert decoder in {"opencv", "ffmpeg"}
    assert len(fps_frames) >= 3

    scene_path = TMP / "scene.avi"
    writer = cv2.VideoWriter(str(scene_path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 48))
    assert writer.isOpened()
    for _ in range(6):
        writer.write(np.zeros((48, 64, 3), dtype=np.uint8))
    for _ in range(6):
        writer.write(np.full((48, 64, 3), 255, dtype=np.uint8))
    writer.release()
    scene_frames, _decoder, _warning = extract_frames(scene_path, TMP / "scene-out", "scene", 1, 0.12, 20)
    assert 2 <= len(scene_frames) <= 4


def test_video_upload_job(client: TestClient):
    cv2 = pytest.importorskip("cv2")
    import numpy as np

    created = client.post("/api/datasets", json={"name": "影片", "val_ratio": 0.2})
    dataset_id = created.json()["id"]
    path = TMP / "upload.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 48))
    if not writer.isOpened():
        pytest.skip("OpenCV 无法写出 AVI")
    for index in range(8):
        frame = np.full((48, 64, 3), index * 20, dtype=np.uint8)
        writer.write(frame)
    writer.release()

    with path.open("rb") as handle:
        response = client.post(
            f"/api/datasets/{dataset_id}/videos",
            files=[("files", ("upload.avi", handle, "video/x-msvideo"))],
        )
    assert response.status_code == 200, response.text
    uploaded = response.json()["items"][0]
    assert uploaded["status"] == "uploaded"
    started = client.post(
        f"/api/datasets/{dataset_id}/videos/start",
        json={"video_ids": [uploaded["id"]], "mode": "fps", "fps": 5, "scene_threshold": 0.18, "max_frames": 20},
    )
    assert started.status_code == 200, started.text
    job_id = uploaded["id"]
    status = "queued"
    body: dict = {}
    for _ in range(80):
        body = client.get(f"/api/videos/{job_id}").json()
        status = body["status"]
        if status in {"succeeded", "failed"}:
            break
        time.sleep(0.15)
    assert status == "succeeded", body
    assert body["extracted"] >= 1
    images = client.get(f"/api/datasets/{dataset_id}/images").json()
    assert images["total"] == body["extracted"]
    assert images["items"][0]["source"] == "video"
