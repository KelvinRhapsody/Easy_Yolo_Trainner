"""形状转成 YOLO 外接框。训练仍用矩形，画面上可以画多边形、圆、线和点。"""

from __future__ import annotations

import json

from app.utils import clamp_box

SHAPES = {"rect", "polygon", "circle", "line", "point"}


def parse_points(raw) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for item in raw or []:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            points.append((float(item[0]), float(item[1])))
    return points


def load_points(payload: str | None) -> list[list[float]]:
    try:
        data = json.loads(payload or "[]")
    except json.JSONDecodeError:
        return []
    return [[x, y] for x, y in parse_points(data)]


def dump_points(points: list[tuple[float, float]]) -> str:
    return json.dumps([[round(x, 6), round(y, 6)] for x, y in points])


def bbox_from_shape(
    shape: str,
    points: list[tuple[float, float]],
    x_center: float,
    y_center: float,
    width: float,
    height: float,
) -> tuple[float, float, float, float]:
    if shape == "rect" and len(points) >= 2:
        x1, y1 = points[0]
        x2, y2 = points[1]
        left, top = min(x1, x2), min(y1, y2)
        box_w, box_h = abs(x2 - x1), abs(y2 - y1)
        return clamp_box(left + box_w / 2, top + box_h / 2, box_w, box_h)
    if shape == "circle" and len(points) >= 2:
        cx, cy = points[0]
        radius = ((points[1][0] - cx) ** 2 + (points[1][1] - cy) ** 2) ** 0.5
        return clamp_box(cx, cy, max(radius * 2, 1e-4), max(radius * 2, 1e-4))
    if shape == "point" and points:
        px, py = points[0]
        return clamp_box(px, py, 0.02, 0.02)
    if points:
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        left, right = min(xs), max(xs)
        top, bottom = min(ys), max(ys)
        box_w = max(right - left, 1e-4)
        box_h = max(bottom - top, 1e-4)
        return clamp_box(left + box_w / 2, top + box_h / 2, box_w, box_h)
    return clamp_box(x_center, y_center, width, height)


def normalize_shape(shape: str, points: list[tuple[float, float]], x_center: float, y_center: float, width: float, height: float):
    kind = shape if shape in SHAPES else "rect"
    if kind == "rect" and len(points) < 2:
        points = [
            (x_center - width / 2, y_center - height / 2),
            (x_center + width / 2, y_center + height / 2),
        ]
    if kind == "point" and not points:
        points = [(x_center, y_center)]
    x_center, y_center, width, height = bbox_from_shape(kind, points, x_center, y_center, width, height)
    return kind, points, x_center, y_center, width, height
