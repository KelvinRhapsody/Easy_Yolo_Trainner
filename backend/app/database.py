from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, URL
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_data_dir

engine: Engine | None = None
SessionLocal = sessionmaker(autoflush=False, autocommit=False, expire_on_commit=False, future=True)


def _enable_fk(dbapi_conn, _connection_record) -> None:
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


def _column_names(conn, table: str) -> set[str]:
    rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
    return {row[1] for row in rows}


def _add_column(conn, table: str, column: str, ddl: str) -> None:
    if column not in _column_names(conn, table):
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))


def _migrate(conn) -> None:
    tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
    if "folders" in tables:
        _add_column(conn, "folders", "archived", "INTEGER DEFAULT 0")
        _add_column(conn, "folders", "archived_at", "DATETIME")
    if "images" in tables:
        _add_column(conn, "images", "folder_id", "VARCHAR(16)")
        _add_column(conn, "images", "location", "VARCHAR(16) DEFAULT 'raw'")
    if "annotations" in tables:
        _add_column(conn, "annotations", "shape", "VARCHAR(16) DEFAULT 'rect'")
        _add_column(conn, "annotations", "points_json", "TEXT DEFAULT '[]'")
    if "train_runs" in tables:
        _add_column(conn, "train_runs", "folder_id", "VARCHAR(16) DEFAULT ''")
        _add_column(conn, "train_runs", "folder_ids_json", "TEXT DEFAULT '[]'")
    if "video_jobs" in tables:
        _add_column(conn, "video_jobs", "file_ext", "VARCHAR(8) DEFAULT ''")
    if "prelabel_jobs" in tables:
        _add_column(conn, "prelabel_jobs", "folder_id", "VARCHAR(16) DEFAULT ''")
        _add_column(conn, "prelabel_jobs", "folder_ids_json", "TEXT DEFAULT '[]'")


def _backfill_folders() -> None:
    from sqlalchemy import select

    from app.models import ImageItem, VideoJob
    from app.services.folders import ensure_named_folder

    db = SessionLocal()
    try:
        orphans = db.scalars(select(ImageItem).where(ImageItem.folder_id.is_(None))).all()
        grouped: dict[tuple[str, str | None], list[ImageItem]] = {}
        for image in orphans:
            grouped.setdefault((image.dataset_id, image.video_id), []).append(image)
        for (dataset_id, video_id), images in grouped.items():
            if video_id:
                job = db.get(VideoJob, video_id)
                name = job.filename if job else f"影片-{video_id[:6]}"
            else:
                name = "上传图片"
            folder = ensure_named_folder(db, dataset_id, name, video_id)
            for image in images:
                image.folder_id = folder.id
        db.commit()
    finally:
        db.close()


def init_db() -> None:
    global engine
    data_dir = get_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    if engine is None:
        engine = create_engine(
            URL.create("sqlite", database=str(data_dir / "app.db")),
            connect_args={"check_same_thread": False},
            future=True,
        )
        event.listen(engine, "connect", _enable_fk)
        SessionLocal.configure(bind=engine)
    from app.models import Base

    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        conn.execute(text("PRAGMA journal_mode=WAL"))
        _migrate(conn)
    _backfill_folders()


def recover_interrupted_jobs() -> None:
    """服务重启后，把还停在排队/执行中的任务标成失败，避免界面一直转圈。"""
    from app.models import PrelabelJob, TrainRun, VideoJob

    db = SessionLocal()
    try:
        now_error = "服务已重启，任务中断。请重新执行。"
        for model in (TrainRun, VideoJob, PrelabelJob):
            rows = db.query(model).filter(model.status.in_(("queued", "running"))).all()
            for row in rows:
                row.status = "failed"
                row.error = now_error
        db.commit()
    finally:
        db.close()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
