"use client";

import { useParams } from "next/navigation";
import { FormEvent, useEffect, useRef, useState } from "react";
import { BrowserPanel } from "@/components/BrowserPanel";
import { DatasetPicker } from "@/components/DatasetPicker";
import { DatasetTabs } from "@/components/Nav";
import { Pill } from "@/components/Pill";
import { Toast } from "@/components/Toast";
import { api, apiUrl, messageOf } from "@/lib/api";
import { formatMap, formatTime } from "@/lib/format";
import type { Dataset, FolderItem, Health, PrelabelJob, TrainRun } from "@/lib/types";

const MODELS = ["yolo11n.pt", "yolo11s.pt", "yolov8n.pt", "yolov8s.pt"];

export default function TrainPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const [dataset, setDataset] = useState<Dataset | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [runs, setRuns] = useState<TrainRun[]>([]);
  const [jobs, setJobs] = useState<PrelabelJob[]>([]);
  const [selected, setSelected] = useState<string>("");
  const [baseModel, setBaseModel] = useState(MODELS[0]);
  const [epochs, setEpochs] = useState(30);
  const [imgsz, setImgsz] = useState(640);
  const [batch, setBatch] = useState(8);
  const [device, setDevice] = useState("auto");
  const [patience, setPatience] = useState(20);
  const [runId, setRunId] = useState("");
  const [confidence, setConfidence] = useState(0.25);
  const [folders, setFolders] = useState<FolderItem[]>([]);
  const [folderIds, setFolderIds] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const logRef = useRef<HTMLPreElement>(null);

  async function reload() {
    const [nextDataset, nextRuns, nextJobs, status, nextFolders] = await Promise.all([
      api<Dataset>(`/api/datasets/${id}`),
      api<TrainRun[]>(`/api/datasets/${id}/runs`),
      api<PrelabelJob[]>(`/api/datasets/${id}/prelabels`),
      api<Health>("/api/health"),
      api<FolderItem[]>(`/api/datasets/${id}/folders`),
    ]);
    setDataset(nextDataset);
    setRuns(nextRuns);
    setJobs(nextJobs);
    setHealth(status);
    setFolders(nextFolders);
    const stored = window.localStorage.getItem(`yolo-train-folders-${id}`);
    if (stored) {
      try {
        const parsed = JSON.parse(stored) as string[];
        if (Array.isArray(parsed)) setFolderIds(parsed.filter((item) => nextFolders.some((folder) => folder.id === item)));
      } catch {
        setFolderIds([]);
      }
    }
    setSelected((current) => current || nextRuns[0]?.id || "");
    setRunId((current) => current || nextRuns.find((run) => run.status === "succeeded")?.id || "");
  }

  useEffect(() => {
    reload().catch((err) => setError(messageOf(err)));
  }, [id]);

  const active = runs.some((run) => run.status === "queued" || run.status === "running") || jobs.some((job) => job.status === "queued" || job.status === "running");

  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => {
      reload().catch((err) => setError(messageOf(err)));
    }, 2000);
    return () => window.clearInterval(timer);
  }, [id, active]);

  const current = runs.find((run) => run.id === selected) || runs[0];

  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [current?.log]);

  async function onTrain(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const run = await api<TrainRun>(`/api/datasets/${id}/train`, {
        method: "POST",
        body: JSON.stringify({
          base_model: baseModel,
          epochs,
          imgsz,
          batch,
          device,
          patience,
          folder_ids: folderIds,
        }),
      });
      setSelected(run.id);
      await reload();
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  async function cancel(run: TrainRun) {
    setError("");
    try {
      await api(`/api/runs/${run.id}/cancel`, { method: "POST" });
      await reload();
    } catch (err) {
      setError(messageOf(err));
    }
  }

  async function exportOnnx(run: TrainRun) {
    setError("");
    setBusy(true);
    try {
      await api(`/api/runs/${run.id}/export-onnx`, { method: "POST" });
      await reload();
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  async function prelabel(event: FormEvent) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      await api(`/api/datasets/${id}/prelabel`, {
        method: "POST",
        body: JSON.stringify({ run_id: runId, confidence, folder_ids: folderIds }),
      });
      await reload();
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  if (!dataset) {
    return <main className="page">{error ? <div className="banner error">{error}</div> : <p>载入中…</p>}</main>;
  }

  const readyRuns = runs.filter((run) => run.status === "succeeded" && run.weights_ready);

  return (
    <main className="page stack">
      <DatasetTabs id={id} name={dataset.name} />
      <Toast error={error} notice={notice} />
      {health && !health.modules.ultralytics && (
        <div className="banner">后端还没装好 Ultralytics。标注可以先做，训练前请在 backend 执行 pip install -r requirements.txt。</div>
      )}
      <section className="stats">
        <div className="stat"><span>已确认图片</span><b>{dataset.confirmed_count}</b></div>
        <div className="stat"><span>待修正</span><b>{dataset.prelabeled_count}</b></div>
        <div className="stat"><span>类别</span><b>{dataset.class_count}</b></div>
        <div className="stat"><span>权重版本</span><b>{runs.filter((run) => run.status === "succeeded").length}</b></div>
      </section>

      <section className="card stack">
        <h2>选择训练集</h2>
        <DatasetPicker
          folders={folders}
          selected={folderIds}
          onChange={(ids) => {
            setFolderIds(ids);
            window.localStorage.setItem(`yolo-train-folders-${id}`, JSON.stringify(ids));
          }}
        />
      </section>

      <section className="split">
        <form className="card" onSubmit={onTrain}>
          <h2>开始训练</h2>
          <p className="muted">上方勾选的文件夹会一起训练。一张都不勾时，使用全部已确认图片。</p>
          <label className="field">
            <span>预训练模型</span>
            <select value={baseModel} onChange={(event) => setBaseModel(event.target.value)}>
              {MODELS.map((model) => <option key={model}>{model}</option>)}
            </select>
          </label>
          <div className="split">
            <label className="field"><span>Epochs</span><input type="number" min={1} max={500} value={epochs} onChange={(event) => setEpochs(Number(event.target.value))} /></label>
            <label className="field">
              <span>图片尺寸</span>
              <select value={imgsz} onChange={(event) => setImgsz(Number(event.target.value))}>
                {[320, 416, 640, 960, 1280].map((size) => <option key={size} value={size}>{size}</option>)}
              </select>
            </label>
          </div>
          <div className="split">
            <label className="field"><span>Batch</span><input type="number" min={1} max={64} value={batch} onChange={(event) => setBatch(Number(event.target.value))} /></label>
            <label className="field">
              <span>装置</span>
              <select value={device} onChange={(event) => setDevice(event.target.value)}>
                <option value="auto">自动</option>
                <option value="cpu">CPU</option>
                <option value="0">GPU 0</option>
                <option value="1">GPU 1</option>
              </select>
            </label>
          </div>
          <label className="field"><span>Patience</span><input type="number" min={0} max={200} value={patience} onChange={(event) => setPatience(Number(event.target.value))} /></label>
          <button className="primary" disabled={busy || active}>
            {active ? "有任务进行中" : busy ? "送出中…" : "开始训练"}
          </button>
        </form>

        <form className="card" onSubmit={prelabel}>
          <h2>AI 预标注</h2>
          <p className="muted">用某个已完成版本，给上方勾选的文件夹里未确认的图片写上虚线框。一张都不勾时，处理全部未确认图片。已确认的图不会被覆盖。</p>
          <label className="field">
            <span>权重版本</span>
            <select value={runId} onChange={(event) => setRunId(event.target.value)} required>
              <option value="" disabled>选择版本</option>
              {readyRuns.map((run) => (
                <option key={run.id} value={run.id}>v{run.version} · {run.base_model} · mAP50 {formatMap(run.best_map50)}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>信心门槛 {confidence.toFixed(2)}</span>
            <input type="range" min={0.05} max={0.9} step={0.01} value={confidence} onChange={(event) => setConfidence(Number(event.target.value))} />
          </label>
          <button className="primary" disabled={busy || active || readyRuns.length === 0}>批量预标注当前范围</button>
          {jobs[0] && (
            <p className="muted">
              最近一次预标注 <Pill value={jobs[0].status} /> {jobs[0].done}/{jobs[0].total || "?"}
              {jobs[0].error ? ` · ${jobs[0].error}` : ""}
            </p>
          )}
        </form>
      </section>

      <BrowserPanel
        title="权重版本"
        items={runs}
        empty="还没有训练版本。"
        searchText={(run) => `v${run.version} ${run.base_model} ${run.class_names.join(" ")}`}
        pageSize={6}
        extra={
          <button
            className="small"
            onClick={() => {
              if (!window.confirm("删除这个资料集的训练中间文件（runs）。已汇出的 .pt / .onnx 会保留。")) return;
              void api<{ bytes_freed: number }>(`/api/datasets/${id}/cleanup-runs`, { method: "POST" })
                .then((result) => setNotice(`已清理训练缓存，释放约 ${(result.bytes_freed / 1024 / 1024).toFixed(1)} MB`))
                .catch((err) => setError(messageOf(err)));
            }}
          >
            清理训练缓存
          </button>
        }
      >
        {(page) => (
          <div className="stack">
            <table>
              <thead>
                <tr>
                  <th>版本</th>
                  <th>状态</th>
                  <th>模型</th>
                  <th>进度</th>
                  <th>mAP50</th>
                  <th>类别</th>
                  <th>时间</th>
                  <th>下载</th>
                </tr>
              </thead>
              <tbody>
                {page.map((run) => (
                  <tr key={run.id} onClick={() => setSelected(run.id)} style={{ cursor: "pointer", background: current?.id === run.id ? "#fff4ec" : undefined }}>
                    <td>v{run.version}</td>
                    <td><Pill value={run.status} /></td>
                    <td>{run.base_model}<br /><span className="muted">{run.imgsz} / batch {run.batch} / {run.device}</span></td>
                    <td>{run.current_epoch}/{run.epochs}</td>
                    <td>{formatMap(run.best_map50)}</td>
                    <td>{run.class_names.join("、") || "—"}</td>
                    <td>{formatTime(run.created_at)}</td>
                    <td>
                      <div className="row">
                        {run.weights_ready && <a className="btn small" href={apiUrl(`/api/runs/${run.id}/download?fmt=pt`)}>PT</a>}
                        {run.onnx_ready && <a className="btn small" href={apiUrl(`/api/runs/${run.id}/download?fmt=onnx`)}>ONNX</a>}
                        {run.weights_ready && !run.onnx_ready && (
                          <button className="small" onClick={(event) => { event.stopPropagation(); void exportOnnx(run); }}>汇出 ONNX</button>
                        )}
                        {(run.status === "queued" || run.status === "running") && (
                          <button className="small danger" onClick={(event) => { event.stopPropagation(); void cancel(run); }}>停止</button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {current && (
              <div className="stack">
                <h3>v{current.version} 日志</h3>
                {current.error && current.status !== "running" && <div className="banner error">{current.error}</div>}
                <pre ref={logRef} className="log">{current.log || "还没有日志。"}</pre>
              </div>
            )}
          </div>
        )}
      </BrowserPanel>
    </main>
  );
}
