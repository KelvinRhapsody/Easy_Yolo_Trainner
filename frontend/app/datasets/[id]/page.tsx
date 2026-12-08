"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";
import { DatasetTabs } from "@/components/Nav";
import { Pill } from "@/components/Pill";
import { api, apiUrl, messageOf, uploadWithProgress } from "@/lib/api";
import { formatTime } from "@/lib/format";
import type { Dataset, FolderItem, ImageItem, LabelClass, VideoJob } from "@/lib/types";

export default function DatasetPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const router = useRouter();
  const [dataset, setDataset] = useState<Dataset | null>(null);
  const [classes, setClasses] = useState<LabelClass[]>([]);
  const [images, setImages] = useState<ImageItem[]>([]);
  const [videos, setVideos] = useState<VideoJob[]>([]);
  const [folders, setFolders] = useState<FolderItem[]>([]);
  const [className, setClassName] = useState("");
  const [filter, setFilter] = useState("");
  const [mode, setMode] = useState<"fps" | "scene">("fps");
  const [fps, setFps] = useState(1);
  const [threshold, setThreshold] = useState(0.18);
  const [maxFrames, setMaxFrames] = useState(300);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [uploadRatio, setUploadRatio] = useState(0);
  const [uploadName, setUploadName] = useState("");
  const [liveJob, setLiveJob] = useState<VideoJob | null>(null);

  async function reload() {
    const [nextDataset, nextClasses, imagePage, nextVideos, nextFolders] = await Promise.all([
      api<Dataset>(`/api/datasets/${id}`),
      api<LabelClass[]>(`/api/datasets/${id}/classes`),
      api<{ items: ImageItem[]; total: number }>(`/api/datasets/${id}/images?limit=1000`),
      api<VideoJob[]>(`/api/datasets/${id}/videos`),
      api<FolderItem[]>(`/api/datasets/${id}/folders`),
    ]);
    setDataset(nextDataset);
    setClasses(nextClasses);
    setImages(imagePage.items);
    setVideos(nextVideos);
    setFolders(nextFolders);
    setLiveJob((current) => {
      const running = nextVideos.find((job) => job.status === "queued" || job.status === "running");
      if (running) return running;
      if (!current) return null;
      return nextVideos.find((job) => job.id === current.id) || current;
    });
  }

  useEffect(() => {
    reload().catch((err) => setError(messageOf(err)));
  }, [id]);

  useEffect(() => {
    if (!liveJob || (liveJob.status !== "queued" && liveJob.status !== "running")) return;
    let stop = false;
    const timer = window.setInterval(() => {
      api<VideoJob>(`/api/videos/${liveJob.id}`)
        .then(async (job) => {
          if (stop) return;
          setLiveJob(job);
          setVideos((current) => current.map((item) => (item.id === job.id ? job : item)));
          if (job.status === "succeeded" || job.status === "failed") {
            await reload();
            if (job.status === "succeeded") setNotice(`「${job.filename}」切帧完成，得到 ${job.extracted} 张图片`);
            else setError(job.error || "切帧失败");
          }
        })
        .catch((err) => {
          if (!stop) setError(messageOf(err));
        });
    }, 700);
    return () => {
      stop = true;
      window.clearInterval(timer);
    };
  }, [id, liveJob?.id, liveJob?.status]);

  async function addClass(event: FormEvent) {
    event.preventDefault();
    setError("");
    try {
      await api(`/api/datasets/${id}/classes`, { method: "POST", body: JSON.stringify({ name: className }) });
      setClassName("");
      await reload();
    } catch (err) {
      setError(messageOf(err));
    }
  }

  async function removeClass(classId: number) {
    if (!window.confirm("删除类别会一并删除这个类别上的框。")) return;
    setError("");
    try {
      await api(`/api/classes/${classId}`, { method: "DELETE" });
      await reload();
    } catch (err) {
      setError(messageOf(err));
    }
  }

  async function uploadImages(fileList: FileList | null) {
    if (!fileList?.length) return;
    setBusy("images");
    setUploadName(fileList.length === 1 ? fileList[0].name : `${fileList.length} 张图片`);
    setError("");
    const body = new FormData();
    Array.from(fileList).forEach((file) => body.append("files", file));
    try {
      const result = await api<{ items: ImageItem[]; errors: string[] }>(`/api/datasets/${id}/images`, {
        method: "POST",
        body,
      });
      setNotice(result.errors.length ? `已上传 ${result.items.length} 张。${result.errors.join("；")}` : `已上传 ${result.items.length} 张。`);
      await reload();
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy("");
    }
  }

  async function uploadVideo(file: File | undefined) {
    if (!file) return;
    setBusy("video");
    setUploadName(file.name);
    setUploadRatio(0);
    setError("");
    setNotice("");
    const body = new FormData();
    body.append("file", file);
    body.append("mode", mode);
    body.append("fps", String(fps));
    body.append("scene_threshold", String(threshold));
    body.append("max_frames", String(maxFrames));
    try {
      const job = await uploadWithProgress<VideoJob>(`/api/datasets/${id}/videos`, body, setUploadRatio);
      setUploadRatio(1);
      setLiveJob(job);
      setVideos((current) => [job, ...current.filter((item) => item.id !== job.id)]);
    } catch (err) {
      setError(messageOf(err));
      setLiveJob(null);
    } finally {
      setBusy("");
    }
  }

  async function setStatus(imageId: string, status: string) {
    setError("");
    try {
      await api(`/api/images/${imageId}/status`, { method: "PATCH", body: JSON.stringify({ status }) });
      await reload();
    } catch (err) {
      setError(messageOf(err));
    }
  }

  async function removeImage(imageId: string) {
    setError("");
    try {
      await api(`/api/images/${imageId}`, { method: "DELETE" });
      await reload();
    } catch (err) {
      setError(messageOf(err));
    }
  }

  async function archiveFolder(folder: FolderItem) {
    if (!window.confirm(`把「${folder.name}」里已确认的图片和标注打成压缩档，并删除这些原图以腾出空间？未确认的图片会留下。权重 .pt / .onnx 不会删。`)) return;
    setError("");
    try {
      const result = await api<{ zip_path: string; image_count: number; bytes_freed: number }>(`/api/folders/${folder.id}/archive`, { method: "POST" });
      setNotice(`已存档 ${result.image_count} 张到 ${result.zip_path}，释放约 ${(result.bytes_freed / 1024 / 1024).toFixed(1)} MB`);
      await reload();
    } catch (err) {
      setError(messageOf(err));
    }
  }

  async function materialize() {
    setError("");
    try {
      const result = await api<{ root: string; train_count: number; val_count: number }>(
        `/api/datasets/${id}/materialize`,
        { method: "POST" },
      );
      setNotice(`YOLO 目录已写出：${result.root}（train ${result.train_count} / val ${result.val_count}）`);
    } catch (err) {
      setError(messageOf(err));
    }
  }

  async function removeDataset() {
    if (!dataset || !window.confirm(`删除资料集「${dataset.name}」？图片和训练记录都会去掉。`)) return;
    await api(`/api/datasets/${id}`, { method: "DELETE" });
    router.push("/");
  }

  const visible = images.filter((image) => !filter || image.status === filter);

  if (!dataset) {
    return <main className="page">{error ? <div className="banner error">{error}</div> : <p>载入中…</p>}</main>;
  }

  return (
    <main className="page stack">
      <DatasetTabs id={id} name={dataset.name} />
      {dataset.description && <p className="muted">{dataset.description}</p>}
      {error && <div className="banner error">{error}</div>}
      {notice && <div className="banner ok">{notice}</div>}

      <section className="stats">
        <div className="stat"><span>图片</span><b>{dataset.image_count}</b></div>
        <div className="stat"><span>已确认</span><b>{dataset.confirmed_count}</b></div>
        <div className="stat"><span>待修正</span><b>{dataset.prelabeled_count}</b></div>
        <div className="stat"><span>类别</span><b>{dataset.class_count}</b></div>
      </section>

      <div className="row">
        <Link className="btn primary" href={`/datasets/${id}/annotate`}>进入标注</Link>
        <Link className="btn" href={`/datasets/${id}/train`}>进入训练</Link>
        <button onClick={() => void materialize()}>写出 YOLO 目录</button>
        <button className="danger" onClick={() => void removeDataset()}>删除资料集</button>
      </div>

      <section className="card stack">
        <h2>文件夹</h2>
        <p className="muted">每次影片切帧会单独放进一个文件夹。标注和训练都可以切换到这个文件夹。</p>
        {folders.map((folder) => (
          <div className="row" key={folder.id}>
            <strong>{folder.name}</strong>
            <span className="muted">{folder.confirmed_count}/{folder.image_count} 已确认</span>
            <Link className="btn small" href={`/datasets/${id}/annotate`} onClick={() => window.localStorage.setItem(`yolo-folder-${id}`, folder.id)}>去标注</Link>
            <button className="small" onClick={() => void archiveFolder(folder)}>存档并清理原图</button>
          </div>
        ))}
        {folders.length === 0 && <p className="muted">还没有文件夹。上传图片或影片后会自动建立。</p>}
      </section>

      <section className="split">
        <div className="card">
          <h2>类别</h2>
          <form className="row" onSubmit={addClass}>
            <input
              value={className}
              onChange={(event) => setClassName(event.target.value)}
              placeholder="例如 安全帽"
              required
            />
            <button className="primary" type="submit">新增</button>
          </form>
          <div className="stack" style={{ marginTop: 12 }}>
            {classes.map((label) => (
              <div className="row" key={label.id}>
                <span className="dot" style={{ background: label.color }} />
                <strong>{label.name}</strong>
                <span className="muted">#{label.yolo_index}</span>
                <button className="small danger" onClick={() => void removeClass(label.id)}>删除</button>
              </div>
            ))}
            {classes.length === 0 && <p className="muted">先建立类别，才能拉框和训练。</p>}
          </div>
        </div>

        <div className="card stack">
          <h2>汇入</h2>
          <label className="field">
            <span>图片（jpg / png / webp / bmp，可多选）</span>
            <input
              type="file"
              accept="image/*"
              multiple
              disabled={busy === "images"}
              onChange={(event) => {
                void uploadImages(event.target.files);
                event.target.value = "";
              }}
            />
          </label>
          <label className="field">
            <span>影片切帧</span>
            <input
              type="file"
              accept="video/*"
              disabled={busy === "video" || liveJob?.status === "queued" || liveJob?.status === "running"}
              onChange={(event) => {
                void uploadVideo(event.target.files?.[0]);
                event.target.value = "";
              }}
            />
          </label>
          <div className="row">
            <label className="row">
              <input type="radio" checked={mode === "fps"} onChange={() => setMode("fps")} /> 固定 FPS
            </label>
            <label className="row">
              <input type="radio" checked={mode === "scene"} onChange={() => setMode("scene")} /> 场景变化
            </label>
          </div>
          {mode === "fps" ? (
            <label className="field">
              <span>每秒抽几张：{fps}</span>
              <input type="range" min={0.2} max={10} step={0.2} value={fps} onChange={(event) => setFps(Number(event.target.value))} />
            </label>
          ) : (
            <label className="field">
              <span>变化门槛 {threshold.toFixed(2)}（越高越少张）</span>
              <input
                type="range"
                min={0.05}
                max={0.6}
                step={0.01}
                value={threshold}
                onChange={(event) => setThreshold(Number(event.target.value))}
              />
            </label>
          )}
          <label className="field">
            <span>最多张数 {maxFrames}</span>
            <input type="range" min={10} max={2000} step={10} value={maxFrames} onChange={(event) => setMaxFrames(Number(event.target.value))} />
          </label>
          {busy === "images" && (
            <div className="job-live">
              <span className="spinner" />
              <div>
                <strong>正在上传图片</strong>
                <p className="muted">{uploadName}</p>
              </div>
            </div>
          )}
          {(busy === "video" || liveJob) && (
            <CutProgress
              uploading={busy === "video"}
              filename={uploadName || liveJob?.filename || "影片"}
              uploadRatio={uploadRatio}
              job={busy === "video" ? null : liveJob}
            />
          )}
          {videos.filter((job) => job.id !== liveJob?.id).slice(0, 3).map((job) => (
            <p key={job.id} className="muted">
              {job.filename} · <Pill value={job.status} /> · {job.extracted} 张
              {job.decoder ? ` · ${job.decoder}` : ""} {formatTime(job.created_at)}
              {job.error ? ` · ${job.error}` : ""}
            </p>
          ))}
        </div>
      </section>

      <section className="card stack">
        <div className="row">
          <h2>图片</h2>
          {["", "unlabeled", "prelabeled", "confirmed"].map((value) => (
            <button key={value || "all"} className={filter === value ? "primary small" : "small"} onClick={() => setFilter(value)}>
              {value === "" ? "全部" : value === "unlabeled" ? "未标注" : value === "prelabeled" ? "待修正" : "已确认"}
            </button>
          ))}
        </div>
        <div className="thumbs">
          {visible.map((image) => (
            <article key={image.id} className="thumb">
              <img src={apiUrl(image.file_url)} alt={image.original_name || image.id} />
              <div className="meta">
                <p title={image.original_name}>{image.original_name || image.id}</p>
                <div className="row">
                  <Pill value={image.status} />
                  <span>{image.box_count} 框</span>
                </div>
                <div className="row">
                  <Link className="btn small" href={`/datasets/${id}/annotate?image=${image.id}`}>标注</Link>
                  {image.status !== "confirmed" ? (
                    <button className="small" onClick={() => void setStatus(image.id, "confirmed")}>纳入</button>
                  ) : (
                    <button className="small" onClick={() => void setStatus(image.id, "unlabeled")}>移出</button>
                  )}
                  <button className="small danger" onClick={() => void removeImage(image.id)}>删除</button>
                </div>
              </div>
            </article>
          ))}
        </div>
        {visible.length === 0 && <p className="muted">这个筛选下没有图片。</p>}
      </section>
    </main>
  );
}

function CutProgress({
  uploading,
  filename,
  uploadRatio,
  job,
}: {
  uploading: boolean;
  filename: string;
  uploadRatio: number;
  job: VideoJob | null;
}) {
  const cutting = !uploading && !!job && (job.status === "queued" || job.status === "running");
  const done = !uploading && job?.status === "succeeded";
  const failed = !uploading && job?.status === "failed";
  let title = "正在上传影片";
  let detail = `${Math.round(uploadRatio * 100)}%`;
  let ratio = uploadRatio;
  let indeterminate = false;
  if (cutting && job) {
    title = job.extracted > 0 ? "正在切帧并写入图片" : "正在读取影片";
    detail = job.extracted > 0 ? `已得到 ${job.extracted} 张，上限 ${job.max_frames} 张` : "后台正在切帧，这一步会持续刷新";
    ratio = job.extracted > 0 ? Math.min(0.98, job.extracted / Math.max(job.max_frames, 1)) : 0;
    indeterminate = job.extracted === 0;
  } else if (done && job) {
    title = "切帧完成";
    detail = `共 ${job.extracted} 张，下面可以直接标注`;
    ratio = 1;
  } else if (failed && job) {
    title = "切帧失败";
    detail = job.error || "请换一个影片再试";
    ratio = 0;
  }
  return (
    <div className={`job-live${failed ? " failed" : ""}`}>
      {done ? <span className="spinner done">✓</span> : <span className="spinner" />}
      <div className="job-live-body">
        <strong>{title}</strong>
        <p className="muted">{filename}</p>
        <div className="bar" aria-hidden="true">
          <div
            className={indeterminate ? "bar-fill indeterminate" : "bar-fill"}
            style={indeterminate ? undefined : { width: `${Math.round(ratio * 100)}%` }}
          />
        </div>
        <p className="muted">{detail}</p>
      </div>
    </div>
  );
}
