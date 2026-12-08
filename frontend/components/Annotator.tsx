"use client";

import { forwardRef, useEffect, useImperativeHandle, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { withBBox } from "@/lib/format";
import type { LabelClass, ShapeDraft, ShapeKind } from "@/lib/types";

type Fit = { ox: number; oy: number; width: number; height: number };
type Point = { x: number; y: number };
type Handle = "nw" | "ne" | "sw" | "se";
type View = { zoom: number; panX: number; panY: number };
type Drag =
  | { mode: "draw"; start: Point; screen: Point }
  | { mode: "move"; start: Point; screen: Point; orig: ShapeDraft; moved: boolean }
  | { mode: "resize"; handle: Handle; orig: ShapeDraft }
  | { mode: "vertex"; index: number; orig: ShapeDraft }
  | { mode: "pan"; screen: Point; panX: number; panY: number };

export type AnnotatorHandle = {
  zoomBy: (factor: number) => void;
  resetView: () => void;
};

type Props = {
  imageUrl: string;
  shapes: ShapeDraft[];
  classes: LabelClass[];
  activeClassId: number | null;
  selectedId: string | null;
  tool: ShapeKind;
  onSelect: (id: string | null) => void;
  onChange: (shapes: ShapeDraft[]) => void;
  onNeedClass: () => void;
};

const emptyView = (): View => ({ zoom: 1, panX: 0, panY: 0 });

export const Annotator = forwardRef<AnnotatorHandle, Props>(function Annotator(
  { imageUrl, shapes, classes, activeClassId, selectedId, tool, onSelect, onChange, onNeedClass },
  ref,
) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const imageRef = useRef<HTMLImageElement | null>(null);
  const fitRef = useRef<Fit | null>(null);
  const dragRef = useRef<Drag | null>(null);
  const viewRef = useRef<View>(emptyView());
  const polyRef = useRef<Point[]>([]);
  const hoverRef = useRef<Point | null>(null);
  const drawRef = useRef<() => void>(() => {});
  const applyZoomRef = useRef<(factor: number, event: WheelEvent | null) => void>(() => {});
  const finishPolygonRef = useRef<(points: Point[]) => void>(() => {});
  const spaceRef = useRef(false);
  const [view, setView] = useState<View>(emptyView());
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(false);
  const [draft, setDraft] = useState<ShapeDraft | null>(null);
  const [polygon, setPolygon] = useState<Point[]>([]);

  useEffect(() => {
    viewRef.current = view;
  }, [view]);

  useEffect(() => {
    polyRef.current = polygon;
  }, [polygon]);

  useEffect(() => {
    const image = new Image();
    image.crossOrigin = "anonymous";
    let cancel = false;
    setLoaded(false);
    setFailed(false);
    setPolygon([]);
    setDraft(null);
    const reset = emptyView();
    viewRef.current = reset;
    setView(reset);
    image.onload = () => {
      if (cancel) return;
      imageRef.current = image;
      setLoaded(true);
    };
    image.onerror = () => {
      if (!cancel) setFailed(true);
    };
    image.src = imageUrl;
    return () => {
      cancel = true;
    };
  }, [imageUrl]);

  useImperativeHandle(ref, () => ({
    zoomBy: (factor: number) => applyZoom(factor, null),
    resetView: () => {
      const next = emptyView();
      viewRef.current = next;
      setView(next);
    },
  }));

  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (!wrap || !canvas) return;
    const observer = new ResizeObserver(() => drawRef.current());
    observer.observe(wrap);
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      applyZoomRef.current(event.deltaY < 0 ? 1.12 : 1 / 1.12, event);
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.code === "Space") {
        spaceRef.current = true;
        event.preventDefault();
      }
      if (!polyRef.current.length) return;
      if (event.key === "Enter" && polyRef.current.length >= 3) {
        event.preventDefault();
        event.stopPropagation();
        finishPolygonRef.current(polyRef.current);
      } else if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        setPolygon([]);
      } else if (event.key === "Backspace") {
        event.preventDefault();
        event.stopPropagation();
        setPolygon((points) => points.slice(0, -1));
      }
    };
    const onKeyUp = (event: KeyboardEvent) => {
      if (event.code === "Space") spaceRef.current = false;
    };
    window.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("keyup", onKeyUp);
    drawRef.current();
    return () => {
      observer.disconnect();
      canvas.removeEventListener("wheel", onWheel);
      window.removeEventListener("keydown", onKeyDown, true);
      window.removeEventListener("keyup", onKeyUp);
    };
  }, [imageUrl]);

  useEffect(() => {
    drawRef.current();
  }, [shapes, classes, selectedId, draft, polygon, loaded, view, tool]);

  function applyZoom(factor: number, event: WheelEvent | null) {
    const wrap = wrapRef.current;
    const image = imageRef.current;
    if (!wrap || !image) return;
    const current = fitOf(viewRef.current, wrap.clientWidth, wrap.clientHeight, image.naturalWidth, image.naturalHeight);
    const rect = canvasRef.current?.getBoundingClientRect();
    const px = event && rect ? event.clientX - rect.left : wrap.clientWidth / 2;
    const py = event && rect ? event.clientY - rect.top : wrap.clientHeight / 2;
    const u = (px - current.ox) / current.width;
    const v = (py - current.oy) / current.height;
    const zoom = Math.min(12, Math.max(0.5, viewRef.current.zoom * factor));
    const base = contain(wrap.clientWidth, wrap.clientHeight, image.naturalWidth, image.naturalHeight);
    const width = base.width * zoom;
    const height = base.height * zoom;
    const next = {
      zoom,
      panX: px - u * width - (wrap.clientWidth - width) / 2,
      panY: py - v * height - (wrap.clientHeight - height) / 2,
    };
    viewRef.current = next;
    setView(next);
  }

  function draw() {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    const image = imageRef.current;
    if (!canvas || !wrap) return;
    const cssW = wrap.clientWidth;
    const cssH = wrap.clientHeight;
    if (cssW < 2 || cssH < 2) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(cssW * dpr);
    canvas.height = Math.round(cssH * dpr);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = "#141210";
    ctx.fillRect(0, 0, cssW, cssH);
    if (!image?.naturalWidth) {
      fitRef.current = null;
      return;
    }
    const fit = fitOf(viewRef.current, cssW, cssH, image.naturalWidth, image.naturalHeight);
    fitRef.current = fit;
    ctx.drawImage(image, fit.ox, fit.oy, fit.width, fit.height);
    const ordered = [...shapes.filter((shape) => shape.id !== selectedId), ...shapes.filter((shape) => shape.id === selectedId)];
    for (const shape of ordered) paintShape(ctx, shape, fit, shape.id === selectedId);
    if (draft) paintShape(ctx, draft, fit, true);
    if (polygon.length) paintPolygonDraft(ctx, polygon, hoverRef.current, fit);
    if (hoverRef.current) paintCrosshair(ctx, hoverRef.current, fit);
  }

  function colorOf(classId: number) {
    return classes.find((item) => item.id === classId)?.color || "#e4572e";
  }
  function nameOf(classId: number) {
    return classes.find((item) => item.id === classId)?.name || "未命名";
  }

  function paintShape(ctx: CanvasRenderingContext2D, shape: ShapeDraft, fit: Fit, selected: boolean) {
    const color = colorOf(shape.class_id);
    ctx.save();
    ctx.strokeStyle = color;
    ctx.fillStyle = hexToRgba(color, selected ? 0.22 : 0.12);
    ctx.lineWidth = selected ? 2.4 : 1.6;
    ctx.setLineDash(shape.source === "ai" ? [7, 5] : []);
    traceShape(ctx, shape, fit, true);
    ctx.setLineDash([]);
    const anchor = toScreen(shape.points[0] || { x: shape.x, y: shape.y }, fit);
    const tag = shape.source === "ai" && shape.confidence != null ? `${nameOf(shape.class_id)} ${Math.round(shape.confidence * 100)}%` : nameOf(shape.class_id);
    ctx.font = "12px Segoe UI, sans-serif";
    const width = ctx.measureText(tag).width + 8;
    ctx.fillStyle = color;
    ctx.fillRect(anchor.x, anchor.y - 18, width, 18);
    ctx.fillStyle = "#fffaf6";
    ctx.fillText(tag, anchor.x + 4, anchor.y - 5);
    if (selected && shape.shape === "rect") {
      const rect = boxScreen(shape, fit);
      for (const point of handlePoints(rect)) {
        ctx.fillStyle = "#fffaf6";
        ctx.strokeStyle = color;
        ctx.strokeRect(point.x - 4, point.y - 4, 8, 8);
        ctx.fillRect(point.x - 4, point.y - 4, 8, 8);
      }
    }
    if (selected && (shape.shape === "polygon" || shape.shape === "line")) {
      for (const point of shape.points) {
        const screen = toScreen(point, fit);
        ctx.fillStyle = "#fffaf6";
        ctx.beginPath();
        ctx.arc(screen.x, screen.y, 4, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    ctx.restore();
  }

  function paintPolygonDraft(ctx: CanvasRenderingContext2D, points: Point[], cursor: Point | null, fit: Fit) {
    ctx.save();
    ctx.strokeStyle = "#f3e7da";
    ctx.fillStyle = "rgba(243,231,218,0.15)";
    ctx.setLineDash([5, 4]);
    ctx.beginPath();
    points.forEach((point, index) => {
      const screen = toScreen(point, fit);
      if (index === 0) ctx.moveTo(screen.x, screen.y);
      else ctx.lineTo(screen.x, screen.y);
    });
    if (cursor) {
      const screen = toScreen(cursor, fit);
      ctx.lineTo(screen.x, screen.y);
    }
    ctx.stroke();
    ctx.restore();
  }

  function paintCrosshair(ctx: CanvasRenderingContext2D, point: Point, fit: Fit) {
    const screen = toScreen(point, fit);
    ctx.save();
    ctx.strokeStyle = "rgba(255,250,244,0.8)";
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(fit.ox, screen.y);
    ctx.lineTo(fit.ox + fit.width, screen.y);
    ctx.moveTo(screen.x, fit.oy);
    ctx.lineTo(screen.x, fit.oy + fit.height);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.beginPath();
    ctx.arc(screen.x, screen.y, 3, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();
  }

  function screenOf(event: ReactPointerEvent) {
    const rect = canvasRef.current!.getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
  }

  function toNorm(screen: Point, fit: Fit): Point {
    return {
      x: Math.min(1, Math.max(0, (screen.x - fit.ox) / fit.width)),
      y: Math.min(1, Math.max(0, (screen.y - fit.oy) / fit.height)),
    };
  }

  function inside(screen: Point, fit: Fit) {
    return screen.x >= fit.ox && screen.y >= fit.oy && screen.x <= fit.ox + fit.width && screen.y <= fit.oy + fit.height;
  }

  function onPointerDown(event: ReactPointerEvent<HTMLCanvasElement>) {
    const fit = fitRef.current;
    if (!fit) return;
    if (event.button === 1 || spaceRef.current) {
      event.preventDefault();
      dragRef.current = { mode: "pan", screen: screenOf(event), panX: viewRef.current.panX, panY: viewRef.current.panY };
      event.currentTarget.setPointerCapture(event.pointerId);
      return;
    }
    if (event.button !== 0) return;
    const screen = screenOf(event);
    event.currentTarget.setPointerCapture(event.pointerId);
    const selected = shapes.find((shape) => shape.id === selectedId);
    if (selected?.shape === "rect") {
      const handle = hitHandle(screen, boxScreen(selected, fit));
      if (handle) {
        dragRef.current = { mode: "resize", handle, orig: selected };
        return;
      }
    }
    if (selected && (selected.shape === "polygon" || selected.shape === "line")) {
      const index = selected.points.findIndex((point) => distance(screen, toScreen(point, fit)) <= 8);
      if (index >= 0) {
        dragRef.current = { mode: "vertex", index, orig: selected };
        return;
      }
    }
    const hit = hitShape(screen, fit);
    if (hit && tool === "rect") {
      onSelect(hit.id);
      dragRef.current = { mode: "move", start: toNorm(screen, fit), screen, orig: hit, moved: false };
      return;
    }
    if (hit && event.detail === 1 && tool !== "polygon") {
      onSelect(hit.id);
      dragRef.current = { mode: "move", start: toNorm(screen, fit), screen, orig: hit, moved: false };
      return;
    }
    if (!inside(screen, fit)) return;
    const point = toNorm(screen, fit);
    if (tool === "polygon") {
      if (!activeClassId) {
        onNeedClass();
        return;
      }
      if (polygon.length >= 3 && distance(screen, toScreen(polygon[0], fit)) <= 10) {
        finishPolygon(polygon);
        return;
      }
      setPolygon((points) => [...points, point]);
      return;
    }
    if (tool === "point") {
      commit("point", [point]);
      return;
    }
    if (!activeClassId) {
      onNeedClass();
      return;
    }
    onSelect(null);
    dragRef.current = { mode: "draw", start: point, screen };
    setDraft(null);
  }

  function onPointerMove(event: ReactPointerEvent<HTMLCanvasElement>) {
    const fit = fitRef.current;
    if (!fit) return;
    const screen = screenOf(event);
    const point = inside(screen, fit) ? toNorm(screen, fit) : null;
    hoverRef.current = point;
    drawRef.current();
    const drag = dragRef.current;
    if (!drag) return;
    if (drag.mode === "pan") {
      const next = {
        ...viewRef.current,
        panX: drag.panX + (screen.x - drag.screen.x),
        panY: drag.panY + (screen.y - drag.screen.y),
      };
      viewRef.current = next;
      setView(next);
      return;
    }
    if (!point) return;
    if (drag.mode === "draw") {
      setDraft(preview(tool, drag.start, point));
      return;
    }
    if (drag.mode === "move") {
      if (Math.hypot(screen.x - drag.screen.x, screen.y - drag.screen.y) < 4) return;
      drag.moved = true;
      const moved = translate(drag.orig, point.x - drag.start.x, point.y - drag.start.y);
      onChange(shapes.map((shape) => (shape.id === moved.id ? moved : shape)));
      return;
    }
    if (drag.mode === "resize") {
      onChange(shapes.map((shape) => (shape.id === drag.orig.id ? resizeRect(drag.orig, drag.handle, point) : shape)));
      return;
    }
    const points = drag.orig.points.map((item, index) => (index === drag.index ? point : item));
    onChange(shapes.map((shape) => (shape.id === drag.orig.id ? withBBox({ ...drag.orig, points, source: "manual", confidence: null }) : shape)));
  }

  function onPointerUp(event: ReactPointerEvent<HTMLCanvasElement>) {
    const drag = dragRef.current;
    dragRef.current = null;
    if (!drag || drag.mode === "pan") return;
    if (drag.mode === "move" && !drag.moved && drag.orig.source === "ai") {
      onChange(shapes.map((shape) => (shape.id === drag.orig.id ? { ...shape, source: "manual", confidence: null } : shape)));
      return;
    }
    if (drag.mode !== "draw") {
      setDraft(null);
      return;
    }
    const fit = fitRef.current;
    const screen = screenOf(event);
    if (!fit || !draft) {
      setDraft(null);
      return;
    }
    const pixelW = draft.w * fit.width;
    const pixelH = draft.h * fit.height;
    if ((tool === "rect" || tool === "circle") && (pixelW < 4 || pixelH < 4)) {
      setDraft(null);
      return;
    }
    if (tool === "line" && Math.hypot(screen.x - drag.screen.x, screen.y - drag.screen.y) < 4) {
      setDraft(null);
      return;
    }
    commit(draft.shape, draft.points);
    setDraft(null);
  }

  function commit(shape: ShapeKind, points: Point[]) {
    if (!activeClassId) {
      onNeedClass();
      return;
    }
    const created = withBBox({
      id: `tmp-${Date.now()}-${Math.random().toString(16).slice(2, 6)}`,
      class_id: activeClassId,
      shape,
      points,
      x: 0,
      y: 0,
      w: 0,
      h: 0,
      source: "manual",
      confidence: null,
    });
    onChange([...shapes, created]);
    onSelect(created.id);
  }

  function finishPolygon(points: Point[]) {
    if (points.length >= 3) commit("polygon", points);
    setPolygon([]);
  }

  drawRef.current = draw;
  applyZoomRef.current = applyZoom;
  finishPolygonRef.current = finishPolygon;

  function preview(kind: ShapeKind, start: Point, end: Point): ShapeDraft | null {
    if (!activeClassId || kind === "polygon" || kind === "point") return null;
    const points = kind === "rect" || kind === "line" || kind === "circle" ? [start, end] : [end];
    return withBBox({
      id: "draft",
      class_id: activeClassId,
      shape: kind,
      points,
      x: 0,
      y: 0,
      w: 0,
      h: 0,
      source: "manual",
      confidence: null,
    });
  }

  function hitShape(screen: Point, fit: Fit): ShapeDraft | null {
    const ordered = [...shapes.filter((shape) => shape.id === selectedId), ...[...shapes].reverse().filter((shape) => shape.id !== selectedId)];
    return ordered.find((shape) => hitTest(shape, screen, fit)) || null;
  }

  return (
    <div ref={wrapRef} className="canvas-wrap">
      <canvas
        ref={canvasRef}
        style={{ cursor: loaded ? "none" : "default" }}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onDoubleClick={() => {
          if (polygon.length >= 3) finishPolygon(polygon.slice(0, -1).length >= 3 ? polygon.slice(0, -1) : polygon);
        }}
        onContextMenu={(event) => event.preventDefault()}
        onPointerLeave={() => {
          hoverRef.current = null;
          dragRef.current = null;
          drawRef.current();
        }}
      />
      <span className="zoom-badge">{Math.round(view.zoom * 100)}%</span>
      {!loaded && !failed && <p className="canvas-hint">正在载入图片…</p>}
      {failed && <p className="canvas-hint">图片载入失败</p>}
      {tool === "polygon" && <p className="draw-hint">单击加点，靠近起点、双击或 Enter 闭合。Backspace 撤销一点。</p>}
    </div>
  );
});

function contain(cssW: number, cssH: number, natW: number, natH: number) {
  const scale = Math.min(cssW / natW, cssH / natH);
  return { width: natW * scale, height: natH * scale };
}

function fitOf(view: View, cssW: number, cssH: number, natW: number, natH: number): Fit {
  const base = contain(cssW, cssH, natW, natH);
  const width = base.width * view.zoom;
  const height = base.height * view.zoom;
  return { ox: (cssW - width) / 2 + view.panX, oy: (cssH - height) / 2 + view.panY, width, height };
}

function toScreen(point: Point, fit: Fit) {
  return { x: fit.ox + point.x * fit.width, y: fit.oy + point.y * fit.height };
}

function boxScreen(shape: ShapeDraft, fit: Fit) {
  return { x: fit.ox + shape.x * fit.width, y: fit.oy + shape.y * fit.height, w: shape.w * fit.width, h: shape.h * fit.height };
}

function traceShape(ctx: CanvasRenderingContext2D, shape: ShapeDraft, fit: Fit, fill: boolean) {
  if (shape.shape === "rect") {
    const rect = boxScreen(shape, fit);
    ctx.beginPath();
    ctx.rect(rect.x, rect.y, rect.w, rect.h);
  } else if (shape.shape === "circle" && shape.points.length >= 2) {
    const center = toScreen(shape.points[0], fit);
    const rim = toScreen(shape.points[1], fit);
    ctx.beginPath();
    ctx.arc(center.x, center.y, Math.hypot(rim.x - center.x, rim.y - center.y), 0, Math.PI * 2);
  } else if (shape.shape === "point" && shape.points[0]) {
    const center = toScreen(shape.points[0], fit);
    ctx.beginPath();
    ctx.arc(center.x, center.y, 5, 0, Math.PI * 2);
  } else if (shape.points.length) {
    ctx.beginPath();
    shape.points.forEach((point, index) => {
      const screen = toScreen(point, fit);
      if (index === 0) ctx.moveTo(screen.x, screen.y);
      else ctx.lineTo(screen.x, screen.y);
    });
    if (shape.shape === "polygon") ctx.closePath();
  }
  if (fill && shape.shape !== "line") ctx.fill();
  ctx.stroke();
}

function hitTest(shape: ShapeDraft, screen: Point, fit: Fit) {
  if (shape.shape === "point" && shape.points[0]) return distance(screen, toScreen(shape.points[0], fit)) <= 8;
  if (shape.shape === "line" && shape.points.length >= 2) {
    return distanceToSegment(screen, toScreen(shape.points[0], fit), toScreen(shape.points[1], fit)) <= 6;
  }
  if (shape.shape === "circle" && shape.points.length >= 2) {
    const center = toScreen(shape.points[0], fit);
    const radius = Math.hypot(toScreen(shape.points[1], fit).x - center.x, toScreen(shape.points[1], fit).y - center.y);
    return Math.abs(distance(screen, center) - radius) <= 6 || distance(screen, center) <= radius;
  }
  if (shape.shape === "polygon" && shape.points.length >= 3) return pointInPolygon(screen, shape.points.map((point) => toScreen(point, fit)));
  const rect = boxScreen(shape, fit);
  return screen.x >= rect.x && screen.y >= rect.y && screen.x <= rect.x + rect.w && screen.y <= rect.y + rect.h;
}

function handlePoints(rect: { x: number; y: number; w: number; h: number }) {
  return [
    { name: "nw" as Handle, x: rect.x, y: rect.y },
    { name: "ne" as Handle, x: rect.x + rect.w, y: rect.y },
    { name: "sw" as Handle, x: rect.x, y: rect.y + rect.h },
    { name: "se" as Handle, x: rect.x + rect.w, y: rect.y + rect.h },
  ];
}

function hitHandle(screen: Point, rect: { x: number; y: number; w: number; h: number }): Handle | null {
  for (const point of handlePoints(rect)) {
    if (Math.abs(screen.x - point.x) <= 8 && Math.abs(screen.y - point.y) <= 8) return point.name;
  }
  return null;
}

function resizeRect(orig: ShapeDraft, handle: Handle, point: Point): ShapeDraft {
  let x1 = orig.points[0]?.x ?? orig.x;
  let y1 = orig.points[0]?.y ?? orig.y;
  let x2 = orig.points[1]?.x ?? orig.x + orig.w;
  let y2 = orig.points[1]?.y ?? orig.y + orig.h;
  if (handle === "nw" || handle === "sw") x1 = point.x;
  if (handle === "ne" || handle === "se") x2 = point.x;
  if (handle === "nw" || handle === "ne") y1 = point.y;
  if (handle === "sw" || handle === "se") y2 = point.y;
  return withBBox({ ...orig, shape: "rect", points: [{ x: x1, y: y1 }, { x: x2, y: y2 }], source: "manual", confidence: null });
}

function translate(orig: ShapeDraft, dx: number, dy: number): ShapeDraft {
  let shiftX = dx;
  let shiftY = dy;
  if (orig.x + shiftX < 0) shiftX = -orig.x;
  if (orig.y + shiftY < 0) shiftY = -orig.y;
  if (orig.x + orig.w + shiftX > 1) shiftX = 1 - (orig.x + orig.w);
  if (orig.y + orig.h + shiftY > 1) shiftY = 1 - (orig.y + orig.h);
  return withBBox({
    ...orig,
    points: orig.points.map((point) => ({ x: point.x + shiftX, y: point.y + shiftY })),
    source: "manual",
    confidence: null,
  });
}

function distance(a: Point, b: Point) {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

function distanceToSegment(point: Point, a: Point, b: Point) {
  const length = Math.hypot(b.x - a.x, b.y - a.y) || 1;
  const t = Math.min(1, Math.max(0, ((point.x - a.x) * (b.x - a.x) + (point.y - a.y) * (b.y - a.y)) / (length * length)));
  return Math.hypot(point.x - (a.x + t * (b.x - a.x)), point.y - (a.y + t * (b.y - a.y)));
}

function pointInPolygon(point: Point, polygon: Point[]) {
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const xi = polygon[i].x;
    const yi = polygon[i].y;
    const xj = polygon[j].x;
    const yj = polygon[j].y;
    const intersect = yi > point.y !== yj > point.y && point.x < ((xj - xi) * (point.y - yi)) / (yj - yi + 0.00001) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}

function hexToRgba(hex: string, alpha: number) {
  const raw = hex.replace("#", "");
  if (raw.length !== 6) return `rgba(228,87,46,${alpha})`;
  return `rgba(${parseInt(raw.slice(0, 2), 16)}, ${parseInt(raw.slice(2, 4), 16)}, ${parseInt(raw.slice(4, 6), 16)}, ${alpha})`;
}
