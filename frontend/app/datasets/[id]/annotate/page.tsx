"use client";

import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Annotator, type AnnotatorHandle } from "@/components/Annotator";
import { HotkeyDialog } from "@/components/HotkeyDialog";
import { DatasetTabs } from "@/components/Nav";
import { Pill } from "@/components/Pill";
import { Toast } from "@/components/Toast";
import { api, apiUrl, messageOf } from "@/lib/api";
import { shapeFromAnnotation, shapeToPayload } from "@/lib/format";
import { DEFAULT_HOTKEYS, actionForCombo, eventToCombo, formatCombo } from "@/lib/hotkeys";
import type { Annotation, Dataset, FolderItem, ImageItem, LabelClass, PrelabelJob, ShapeDraft, ShapeKind, TrainRun } from "@/lib/types";

export default function AnnotatePage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const [dataset, setDataset] = useState<Dataset | null>(null);
  const [classes, setClasses] = useState<LabelClass[]>([]);
  const [images, setImages] = useState<ImageItem[]>([]);
  const [index, setIndex] = useState(0);
  const [filter, setFilter] = useState("");
  const [boxes, setBoxes] = useState<ShapeDraft[]>([]);
  const [activeClassId, setActiveClassId] = useState<number | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [runs, setRuns] = useState<TrainRun[]>([]);
  const [folders, setFolders] = useState<FolderItem[]>([]);
  const [folderId, setFolderId] = useState("");
  const [tool, setTool] = useState<ShapeKind>("rect");
  const [hotkeys, setHotkeys] = useState<Record<string, string>>(DEFAULT_HOTKEYS);
  const [hotkeyOpen, setHotkeyOpen] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const indexRef = useRef(0);
  const annoRef = useRef<AnnotatorHandle>(null);
  const actions = useRef({
    save: async () => {},
    jump: async (_next: number) => {},
    removeSelected: () => {},
    pickClass: (_offset: number) => {},
    acceptAi: () => {},
    batch: async () => {},
    setTool: (_tool: ShapeKind) => {},
  });

  const visible = images.filter((item) => (!filter || item.status === filter) && (!folderId || item.folder_id === folderId));
  const image = visible[index];
  indexRef.current = index;

  useEffect(() => {
    let cancel = false;
    Promise.all([
      api<Dataset>(`/api/datasets/${id}`),
      api<LabelClass[]>(`/api/datasets/${id}/classes`),
      api<{ items: ImageItem[] }>(`/api/datasets/${id}/images?limit=1000`),
      api<TrainRun[]>(`/api/datasets/${id}/runs`),
      api<FolderItem[]>(`/api/datasets/${id}/folders`),
      api<{ bindings: Record<string, string> }>("/api/settings/hotkeys"),
    ])
      .then(([nextDataset, nextClasses, imagePage, nextRuns, nextFolders, hotkeyBody]) => {
        if (cancel) return;
        setDataset(nextDataset);
        setClasses(nextClasses);
        setImages(imagePage.items);
        setRuns(nextRuns);
        setFolders(nextFolders);
        setHotkeys({ ...DEFAULT_HOTKEYS, ...hotkeyBody.bindings });
        const stored = window.localStorage.getItem(`yolo-folder-${id}`) || "";
        if (stored && nextFolders.some((folder) => folder.id === stored)) setFolderId(stored);
        setActiveClassId((current) => current ?? nextClasses[0]?.id ?? null);
        const target = new URLSearchParams(window.location.search).get("image");
        if (target) {
          const found = imagePage.items.findIndex((item) => item.id === target);
          if (found >= 0) setIndex(found);
        }
      })
      .catch((err) => setError(messageOf(err)));
    return () => {
      cancel = true;
    };
  }, [id]);

  useEffect(() => {
    if (!image) {
      setBoxes([]);
      return;
    }
    let cancel = false;
    api<Annotation[]>(`/api/images/${image.id}/annotations`)
      .then((rows) => {
        if (cancel) return;
        setBoxes(rows.map(shapeFromAnnotation));
        setDirty(false);
        setSelectedId(null);
      })
      .catch((err) => setError(messageOf(err)));
    return () => {
      cancel = true;
    };
  }, [image?.id, reloadKey]);

  useEffect(() => {
    if (index > visible.length - 1) setIndex(Math.max(0, visible.length - 1));
  }, [filter, visible.length, index]);

  function mark(next: ShapeDraft[]) {
    setBoxes(next);
    setDirty(true);
  }

  async function save() {
    if (!image) return;
    setError("");
    const saved = await api<Annotation[]>(`/api/images/${image.id}/annotations`, {
      method: "PUT",
      body: JSON.stringify({ boxes: boxes.map(shapeToPayload), confirm: true }),
    });
    setBoxes(saved.map(shapeFromAnnotation));
    setDirty(false);
    setImages((current) =>
      current.map((item) => (item.id === image.id ? { ...item, status: "confirmed", box_count: saved.length } : item)),
    );
    setNotice("已保存并纳入训练集");
  }

  async function saveAndNext() {
    await save();
    if (indexRef.current < visible.length - 1) setIndex(indexRef.current + 1);
  }

  async function jump(nextIndex: number) {
    if (nextIndex < 0 || nextIndex >= visible.length || nextIndex === index) return;
    try {
      if (dirty) await save();
      setIndex(nextIndex);
      setNotice("");
    } catch (err) {
      setError(messageOf(err));
    }
  }

  function removeSelected() {
    if (!selectedId) return;
    mark(boxes.filter((box) => box.id !== selectedId));
    setSelectedId(null);
  }

  function pickClass(offset: number) {
    const label = classes[offset];
    if (label) setActiveClassId(label.id);
  }

  async function changeFilter(value: string) {
    if (dirty) {
      try {
        await save();
      } catch (err) {
        setError(messageOf(err));
        return;
      }
    }
    setFilter(value);
    setIndex(0);
  }

  function chooseFolder(value: string) {
    void (async () => {
      if (dirty) {
        try {
          await save();
        } catch (err) {
          setError(messageOf(err));
          return;
        }
      }
      setFolderId(value);
      window.localStorage.setItem(`yolo-folder-${id}`, value);
      setIndex(0);
    })();
  }

  function acceptAi() {
    if (!boxes.some((shape) => shape.source === "ai")) return;
    mark(boxes.map((shape) => (shape.source === "ai" ? { ...shape, source: "manual", confidence: null } : shape)));
    setNotice("虚线框已改成实线，保存后纳入训练集");
  }

  async function batchAi() {
    const run = runs.find((item) => item.status === "succeeded" && item.weights_ready);
    if (!run) {
      setError("还没有可用的训练权重。请先完成一次训练。");
      return;
    }
    setError("");
    const job = await api<PrelabelJob>(`/api/datasets/${id}/prelabel`, {
      method: "POST",
      body: JSON.stringify({ run_id: run.id, confidence: 0.25, folder_id: folderId }),
    });
    for (let attempt = 0; attempt < 240; attempt += 1) {
      const current = await api<PrelabelJob>(`/api/prelabel/${job.id}`);
      setNotice(`批量预标注 ${current.done}/${current.total || "?"}`);
      if (current.status === "succeeded") {
        const imagePage = await api<{ items: ImageItem[] }>(`/api/datasets/${id}/images?limit=1000`);
        setImages(imagePage.items);
        setReloadKey((value) => value + 1);
        setNotice(`批量预标注完成，写了 ${current.labeled} 张。点虚线可改成实线。`);
        return;
      }
      if (current.status === "failed") throw new Error(current.error || "批量预标注失败");
      await new Promise((resolve) => window.setTimeout(resolve, 800));
    }
  }

  actions.current = { save, jump, removeSelected, pickClass, acceptAi, batch: batchAi, setTool };

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const tag = (event.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      const combo = eventToCombo(event);
      const action = combo ? actionForCombo(combo, hotkeys) : null;
      if (!action) return;
      if (action === "delete") {
        event.preventDefault();
        actions.current.removeSelected();
      } else if (action === "save") {
        event.preventDefault();
        void actions.current.save().catch((err) => setError(messageOf(err)));
      } else if (action === "prev") {
        event.preventDefault();
        void actions.current.jump(indexRef.current - 1);
      } else if (action === "next") {
        event.preventDefault();
        void actions.current.jump(indexRef.current + 1);
      } else if (action.startsWith("class_")) {
        actions.current.pickClass(Number(action.slice(6)) - 1);
      } else if (action === "tool_rect") actions.current.setTool("rect");
      else if (action === "tool_polygon") actions.current.setTool("polygon");
      else if (action === "tool_circle") actions.current.setTool("circle");
      else if (action === "tool_line") actions.current.setTool("line");
      else if (action === "tool_point") actions.current.setTool("point");
      else if (action === "accept_ai") actions.current.acceptAi();
      else if (action === "batch_ai") void actions.current.batch().catch((err) => setError(messageOf(err)));
      else if (action === "zoom_in") annoRef.current?.zoomBy(1.12);
      else if (action === "zoom_out") annoRef.current?.zoomBy(1 / 1.12);
      else if (action === "zoom_reset") annoRef.current?.resetView();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [hotkeys]);

  async function prelabelCurrent() {
    if (!image) return;
    const run = runs.find((item) => item.status === "succeeded" && item.weights_ready);
    if (!run) {
      setError("还没有可用的训练权重。请先到训练页完成一次训练。");
      return;
    }
    setError("");
    try {
      if (dirty) await save();
      const job = await api<PrelabelJob>(`/api/datasets/${id}/prelabel`, {
        method: "POST",
        body: JSON.stringify({ run_id: run.id, confidence: 0.25, image_ids: [image.id] }),
      });
      for (let attempt = 0; attempt < 120; attempt += 1) {
        const current = await api<PrelabelJob>(`/api/prelabel/${job.id}`);
        if (current.status === "succeeded") {
          const fresh = await api<ImageItem>(`/api/images/${image.id}`);
          setImages((rows) => rows.map((item) => (item.id === fresh.id ? fresh : item)));
          setReloadKey((value) => value + 1);
          setNotice(`已用 v${run.version} 写上预标注。虚线框改完后请再保存，才会重新纳入训练。`);
          return;
        }
        if (current.status === "failed") throw new Error(current.error || "预标注失败");
        await new Promise((resolve) => window.setTimeout(resolve, 800));
      }
      setError("预标注超时，请稍后刷新。");
    } catch (err) {
      setError(messageOf(err));
    }
  }

  const selected = boxes.find((box) => box.id === selectedId) || null;

  if (!dataset) {
    return <main className="page">{error ? <div className="banner error">{error}</div> : <p>载入中…</p>}</main>;
  }

  return (
    <main className="page wide studio stack">
      <DatasetTabs id={id} name={dataset.name} />
      <Toast error={error} notice={notice} />
      <div className="anno-shell">
        <aside className="filmstrip">
          <div className="row" style={{ marginBottom: 8 }}>
            {[
              ["", "全部"],
              ["unlabeled", "未标"],
              ["prelabeled", "待修"],
              ["confirmed", "已确认"],
            ].map(([value, label]) => (
              <button key={value || "all"} className={filter === value ? "primary small" : "small"} onClick={() => void changeFilter(value)}>
                {label}
              </button>
            ))}
          </div>
          {visible.map((item, itemIndex) => (
            <button
              key={item.id}
              className={itemIndex === index ? "shot active" : "shot"}
              onClick={() => void jump(itemIndex)}
            >
              <img src={apiUrl(item.file_url)} alt="" />
              <small>
                {itemIndex + 1}. {item.original_name || item.id} · {item.box_count} 框
              </small>
            </button>
          ))}
          {visible.length === 0 && <p className="muted">没有图片。回到资料页上传或抽帧。</p>}
        </aside>

        <section className="stage-wrap">
          <div className="toolbar">
            <div className="row">
              <select value={folderId} onChange={(event) => chooseFolder(event.target.value)}>
                <option value="">全部文件夹</option>
                <optgroup label="工作文件夹">
                  {folders.filter((folder) => !folder.archived).map((folder) => (
                    <option key={folder.id} value={folder.id}>{folder.name} ({folder.image_count})</option>
                  ))}
                </optgroup>
                <optgroup label="归档">
                  {folders.filter((folder) => folder.archived).map((folder) => (
                    <option key={folder.id} value={folder.id}>{folder.name} ({folder.image_count})</option>
                  ))}
                </optgroup>
              </select>
              {(
                [
                  ["rect", "矩形"],
                  ["polygon", "多边形"],
                  ["circle", "圆形"],
                  ["line", "线段"],
                  ["point", "点"],
                ] as const
              ).map(([value, label]) => (
                <button key={value} className={tool === value ? "primary small" : "small"} onClick={() => setTool(value)}>
                  {label}
                </button>
              ))}
              <button onClick={() => void jump(index - 1)} disabled={!image || index <= 0}>上一张</button>
              <button onClick={() => void jump(index + 1)} disabled={!image || index >= visible.length - 1}>下一张</button>
              <span className="muted">{image ? `${index + 1} / ${visible.length}` : "0 / 0"}</span>
              {image && <Pill value={image.status} />}
              {dirty && <span className="pill warn">未保存</span>}
            </div>
            <div className="row">
              <button className="small" onClick={() => setHotkeyOpen(true)}>快捷键</button>
              <button className="small" onClick={() => void batchAi().catch((err) => setError(messageOf(err)))}>批量预标注</button>
              <button className="small" onClick={() => void prelabelCurrent()} disabled={!image}>预标注此图</button>
              <button className="primary" onClick={() => void saveAndNext().catch((err) => setError(messageOf(err)))} disabled={!image}>
                {index < visible.length - 1 ? "保存并下一张" : "保存并纳入"}
              </button>
            </div>
          </div>
          {image ? (
            <Annotator
              ref={annoRef}
              imageUrl={apiUrl(image.file_url)}
              shapes={boxes}
              classes={classes}
              activeClassId={activeClassId}
              selectedId={selectedId}
              tool={tool}
              onSelect={setSelectedId}
              onChange={mark}
              onNeedClass={() => setError("请先在右侧选一个类别，或回到资料页建立类别。")}
            />
          ) : (
            <div className="canvas-wrap">
              <p className="canvas-hint">没有可标注的图片</p>
            </div>
          )}
          {image && <p className="muted">{image.original_name || image.id} · {image.width}×{image.height}</p>}
        </section>

        <aside className="inspector">
          <h2>类别</h2>
          {classes.map((label, classIndex) => (
            <button
              key={label.id}
              className={label.id === activeClassId ? "class-btn active" : "class-btn"}
              onClick={() => setActiveClassId(label.id)}
            >
              <span className="dot" style={{ background: label.color }} />
              {classIndex < 9 ? `${classIndex + 1}. ` : ""}
              {label.name}
            </button>
          ))}
          {classes.length === 0 && <p className="muted">还没有类别。</p>}

          <h2 style={{ margin: "16px 0 8px" }}>选中的形状</h2>
          {selected ? (
            <div className="stack">
              <label className="field">
                <span>类别</span>
                <select
                  value={selected.class_id}
                  onChange={(event) => {
                    const classId = Number(event.target.value);
                    mark(boxes.map((box) => (box.id === selected.id ? { ...box, class_id: classId, source: "manual", confidence: null } : box)));
                  }}
                >
                  {classes.map((label) => (
                    <option key={label.id} value={label.id}>{label.name}</option>
                  ))}
                </select>
              </label>
              <p className="muted">
                {selected.shape === "rect" ? "矩形" : selected.shape === "polygon" ? "多边形" : selected.shape === "circle" ? "圆形" : selected.shape === "line" ? "线段" : "点"}
                {" · "}
                {selected.source === "ai" ? "AI 虚线，单击可改成实线" : "手动实线"}
                {selected.confidence != null ? ` · ${Math.round(selected.confidence * 100)}%` : ""}
              </p>
            </div>
          ) : (
            <p className="muted">拖出矩形、圆或线，单击加点画多边形。滚轮缩放，按住空格拖动画布。</p>
          )}

          <h2 style={{ margin: "16px 0 8px" }}>快捷键</h2>
          <p className="help">
            当前方案可在「快捷键」里改，会长期保存。
            <br />
            保存 {formatCombo(hotkeys.save)}，上一张 {formatCombo(hotkeys.prev)}，下一张 {formatCombo(hotkeys.next)}。
            <br />
            虚线框单击后变成实线。十字虚线跟着光标，方便对齐。
          </p>
        </aside>
      </div>
      {hotkeyOpen && (
        <HotkeyDialog
          bindings={hotkeys}
          onClose={() => setHotkeyOpen(false)}
          onSave={async (bindings) => {
            const saved = await api<{ bindings: Record<string, string> }>("/api/settings/hotkeys", {
              method: "PUT",
              body: JSON.stringify({ bindings }),
            });
            setHotkeys(saved.bindings);
            setHotkeyOpen(false);
            setNotice("快捷键方案已保存");
          }}
        />
      )}
    </main>
  );
}
