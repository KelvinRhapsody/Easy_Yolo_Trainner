from __future__ import annotations

import logging
import shutil
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_data_dir
from app.database import init_db, recover_interrupted_jobs
from app.routers import media, platform

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    recover_interrupted_jobs()
    yield


app = FastAPI(title="YOLO 半自动标注与训练平台", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(platform.router)
app.include_router(media.router)


@app.get("/")
def root() -> dict:
    return {"message": "YOLO 标注训练平台 API", "docs": "/docs", "health": "/api/health"}


@app.get("/api/health")
def health() -> dict:
    modules: dict[str, bool] = {}
    for name in ("cv2", "ultralytics", "onnx"):
        try:
            __import__(name)
            modules[name] = True
        except Exception:
            modules[name] = False
    return {
        "ok": True,
        "app": "yolo-semi-auto",
        "version": "1.0.0",
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "modules": modules,
        "data_dir": str(get_data_dir()),
    }
