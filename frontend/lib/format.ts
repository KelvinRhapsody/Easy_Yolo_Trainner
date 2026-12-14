import type { Annotation, ShapeDraft, ShapeKind } from "./types";

export function shapeFromAnnotation(row: Annotation): ShapeDraft {
  const points = (row.points || []).map(([x, y]) => ({ x, y }));
  const shape = row.shape || "rect";
  if (shape === "rect" && points.length < 2) {
    points.push(
      { x: row.x_center - row.width / 2, y: row.y_center - row.height / 2 },
      { x: row.x_center + row.width / 2, y: row.y_center + row.height / 2 },
    );
  }
  return withBBox({
    id: String(row.id),
    class_id: row.class_id,
    shape,
    points,
    x: row.x_center - row.width / 2,
    y: row.y_center - row.height / 2,
    w: row.width,
    h: row.height,
    source: row.source,
    confidence: row.confidence,
  });
}

export function shapeToPayload(shape: ShapeDraft) {
  return {
    class_id: shape.class_id,
    x_center: shape.x + shape.w / 2,
    y_center: shape.y + shape.h / 2,
    width: shape.w,
    height: shape.h,
    shape: shape.shape,
    points: shape.points.map((point) => [point.x, point.y]),
    source: shape.source,
    confidence: shape.confidence,
  };
}

export function withBBox(shape: ShapeDraft): ShapeDraft {
  const box = boundsOf(shape.shape, shape.points);
  return { ...shape, ...box };
}

export function boundsOf(shape: ShapeKind, points: { x: number; y: number }[]) {
  if (shape === "rect" && points.length >= 2) {
    const left = Math.min(points[0].x, points[1].x);
    const top = Math.min(points[0].y, points[1].y);
    const w = Math.abs(points[1].x - points[0].x);
    const h = Math.abs(points[1].y - points[0].y);
    return clampBounds(left, top, w, h);
  }
  if (shape === "circle" && points.length >= 2) {
    const radius = Math.hypot(points[1].x - points[0].x, points[1].y - points[0].y);
    return clampBounds(points[0].x - radius, points[0].y - radius, radius * 2, radius * 2);
  }
  if (shape === "point" && points[0]) {
    return clampBounds(points[0].x - 0.01, points[0].y - 0.01, 0.02, 0.02);
  }
  if (!points.length) return { x: 0, y: 0, w: 0.01, h: 0.01 };
  const xs = points.map((point) => point.x);
  const ys = points.map((point) => point.y);
  const left = Math.min(...xs);
  const top = Math.min(...ys);
  return clampBounds(left, top, Math.max(Math.max(...xs) - left, 0.001), Math.max(Math.max(...ys) - top, 0.001));
}

function clampBounds(x: number, y: number, w: number, h: number) {
  const width = Math.min(Math.max(w, 0.001), 1);
  const height = Math.min(Math.max(h, 0.001), 1);
  return {
    x: Math.min(Math.max(x, 0), 1 - width),
    y: Math.min(Math.max(y, 0), 1 - height),
    w: width,
    h: height,
  };
}

const LABELS: Record<string, string> = {
  unlabeled: "未标注",
  prelabeled: "待修正",
  confirmed: "已确认",
  uploaded: "待切片",
  queued: "排队中",
  running: "进行中",
  succeeded: "完成",
  failed: "失败",
  cancelled: "已停止",
  upload: "上传",
  video: "影片",
  manual: "手动",
  ai: "AI",
  fps: "固定 FPS",
  scene: "场景变化",
};

export function statusLabel(value: string): string {
  return LABELS[value] || value;
}

export function formatTime(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

export function formatMap(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  return value.toFixed(3);
}
