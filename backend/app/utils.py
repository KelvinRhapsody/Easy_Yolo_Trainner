from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone


def new_id() -> str:
    return uuid.uuid4().hex[:16]


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.isoformat(timespec="seconds") + "Z"


def clamp_box(x_center: float, y_center: float, width: float, height: float) -> tuple[float, float, float, float]:
    width = min(max(float(width), 1e-6), 1.0)
    height = min(max(float(height), 1e-6), 1.0)
    x_center = min(max(float(x_center), width / 2), 1.0 - width / 2)
    y_center = min(max(float(y_center), height / 2), 1.0 - height / 2)
    return x_center, y_center, width, height


def safe_stem(name: str) -> str:
    cleaned = re.sub(r"[^\w.\-]+", "_", name, flags=re.UNICODE).strip("._")
    return (cleaned or "model")[:80]
