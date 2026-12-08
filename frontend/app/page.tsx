"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";
import { api, messageOf } from "@/lib/api";
import { formatTime } from "@/lib/format";
import type { Dataset, Health } from "@/lib/types";

export default function HomePage() {
  const router = useRouter();
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [valRatio, setValRatio] = useState(0.2);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function reload() {
    const [rows, status] = await Promise.all([api<Dataset[]>("/api/datasets"), api<Health>("/api/health")]);
    setDatasets(rows);
    setHealth(status);
  }

  useEffect(() => {
    reload().catch((err) => setError(messageOf(err)));
  }, []);

  async function onCreate(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const created = await api<Dataset>("/api/datasets", {
        method: "POST",
        body: JSON.stringify({ name, description, val_ratio: valRatio }),
      });
      router.push(`/datasets/${created.id}`);
    } catch (err) {
      setError(messageOf(err));
      setBusy(false);
    }
  }

  return (
    <main className="page stack">
      <section>
        <p className="eyebrow">Local workstation</p>
        <h1>把影片变成可迭代的 YOLO 资料集</h1>
        <p className="lede">
          上传影片或图片，在画布上框选，训练一版权重，再用这版权重给没标过的图做预标注。改完框之后重新训练，最后下载 .pt 和 .onnx。
        </p>
        {health && (
          <div className="health">
            <span className={`pill ${health.modules.cv2 ? "succeeded" : "failed"}`}>OpenCV {health.modules.cv2 ? "已安装" : "未安装"}</span>
            <span className={`pill ${health.modules.ultralytics ? "succeeded" : "warn"}`}>
              Ultralytics {health.modules.ultralytics ? "已安装" : "未安装"}
            </span>
            <span className={`pill ${health.ffmpeg ? "succeeded" : "warn"}`}>FFmpeg {health.ffmpeg ? "可用" : "未安装，将改用 OpenCV"}</span>
            <span className={`pill ${health.modules.onnx ? "succeeded" : "warn"}`}>ONNX {health.modules.onnx ? "可汇出" : "未安装"}</span>
          </div>
        )}
      </section>

      {error && <div className="banner error">{error}</div>}

      <section className="split">
        <form className="card" onSubmit={onCreate}>
          <h2>新建资料集</h2>
          <label className="field">
            <span>名称</span>
            <input value={name} onChange={(event) => setName(event.target.value)} required maxLength={120} />
          </label>
          <label className="field">
            <span>说明</span>
            <textarea value={description} onChange={(event) => setDescription(event.target.value)} />
          </label>
          <label className="field">
            <span>验证集比例 {valRatio.toFixed(2)}</span>
            <input
              type="range"
              min={0.05}
              max={0.5}
              step={0.05}
              value={valRatio}
              onChange={(event) => setValRatio(Number(event.target.value))}
            />
          </label>
          <button className="primary" disabled={busy || !name.trim()}>
            {busy ? "建立中…" : "建立并进入"}
          </button>
        </form>
        <div className="card">
          <h2>怎么走一轮</h2>
          <ol className="help">
            <li>建立类别，上传图片，或上传影片按 FPS / 场景变化切成图。</li>
            <li>在标注页拉框，保存后图片会变成「已确认」，才会进入训练。</li>
            <li>到训练页开训。完成后下载 .pt / .onnx，或拿这个版本去预标注。</li>
            <li>预标注的虚线框改完再保存，然后训练下一版。</li>
          </ol>
        </div>
      </section>

      <section className="dataset-grid">
        {datasets.map((dataset) => (
          <Link key={dataset.id} href={`/datasets/${dataset.id}`} className="dataset-card">
            <span className="muted">{formatTime(dataset.created_at)}</span>
            <h2>{dataset.name}</h2>
            <p className="muted">{dataset.description || "没有说明"}</p>
            <div className="row" style={{ marginTop: 12 }}>
              <span className="muted">
                {dataset.confirmed_count}/{dataset.image_count} 张已确认 · {dataset.class_count} 类
                {dataset.prelabeled_count > 0 ? ` · ${dataset.prelabeled_count} 张待修正` : ""}
              </span>
            </div>
          </Link>
        ))}
        {datasets.length === 0 && <div className="card">还没有资料集。</div>}
      </section>
    </main>
  );
}
