const state = {
  scan: null,
  selected: new Set(),
};

const $ = (id) => document.getElementById(id);

async function api(path, body) {
  const response = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const payload = await response.json();
  if (!response.ok || payload.ok === false) {
    throw new Error(payload.error || "请求失败");
  }
  return payload;
}

function showBanner(el, text, kind) {
  el.className = `banner ${kind || ""}`;
  el.textContent = text;
  el.classList.remove("hidden");
}

function hide(el) {
  el.classList.add("hidden");
}

function datasetCard(item) {
  const checked = state.selected.has(item.key) ? "checked" : "";
  const classes = (item.class_names || []).join("、") || "无类别";
  const warnings = (item.warnings || []).join("；");
  return `
    <label class="item">
      <input type="checkbox" data-key="${item.key}" ${checked} />
      <span>
        <strong>${escapeHtml(item.name)}</strong>
        <span class="meta">
          ${escapeHtml(item.pack_label)} · ${item.kind === "yolo" ? "YOLO 目录" : "原项目资料集"}<br />
          图片 ${item.image_count} · 已确认 ${item.confirmed_count} · 标注 ${item.annotation_count} · 文件夹 ${item.folder_count}<br />
          类别：${escapeHtml(classes)}
          ${warnings ? `<br />${escapeHtml(warnings)}` : ""}
        </span>
      </span>
    </label>
  `;
}

function escapeHtml(value) {
  return String(value || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function renderLists() {
  const local = state.scan?.local?.datasets || [];
  const external = state.scan?.external?.datasets || [];
  $("localList").innerHTML = local.length ? local.map(datasetCard).join("") : `<p class="muted">没有扫到本机资料集。</p>`;
  $("externalList").innerHTML = external.length ? external.map(datasetCard).join("") : `<p class="muted">ExternalData 里还没有资料集。</p>`;
  document.querySelectorAll("input[data-key]").forEach((input) => {
    input.addEventListener("change", () => {
      if (input.checked) state.selected.add(input.dataset.key);
      else state.selected.delete(input.dataset.key);
    });
  });
}

function currentPayload() {
  return {
    project_root: $("projectRoot").value.trim(),
    external_dir: $("externalDir").value.trim(),
    keys: [...state.selected],
    name: $("newName").value.trim(),
    description: $("newDesc").value.trim(),
  };
}

async function scan() {
  $("scanBtn").disabled = true;
  $("scanHint").textContent = "正在扫描…";
  hide($("resultBox"));
  try {
    const payload = await api("/api/scan", currentPayload());
    state.scan = payload;
    const valid = new Set((payload.datasets || []).map((item) => item.key));
    state.selected = new Set([...state.selected].filter((key) => valid.has(key)));
    renderLists();
    const warnings = [...(payload.local.warnings || []), ...(payload.external.warnings || [])];
    if (payload.local.backend_running) {
      warnings.unshift("原项目后端正在运行。合并前请先关掉后端窗口。");
    }
    if (warnings.length) showBanner($("pathWarnings"), warnings.join(" "), "warn");
    else hide($("pathWarnings"));
    $("scanHint").textContent = `本机 ${payload.local.datasets.length} 个，外部 ${payload.external.datasets.length} 个`;
  } catch (error) {
    showBanner($("pathWarnings"), error.message, "error");
    $("scanHint").textContent = "";
  } finally {
    $("scanBtn").disabled = false;
  }
}

function renderPreview(preview) {
  const classes = (preview.classes || []).map((item) => `${item.yolo_index}: ${item.name}`).join("，") || "无";
  const sources = (preview.selected || []).map((item) => `${item.pack_label} / ${item.name}`).join("；");
  $("previewBox").classList.remove("hidden");
  $("previewBox").innerHTML = `
    <strong>将新建资料集「${escapeHtml(preview.name)}」</strong>
    <ul>
      <li>来源：${escapeHtml(sources)}</li>
      <li>图片 ${preview.image_count}，已确认 ${preview.confirmed_count}，标注 ${preview.annotation_count}</li>
      <li>合并后类别：${escapeHtml(classes)}</li>
      <li>原有资料集不会被修改</li>
    </ul>
    ${(preview.warnings || []).length ? `<p class="muted">${escapeHtml(preview.warnings.join("；"))}</p>` : ""}
  `;
}

async function preview() {
  hide($("resultBox"));
  try {
    const payload = await api("/api/preview", currentPayload());
    renderPreview(payload.preview);
  } catch (error) {
    showBanner($("resultBox"), error.message, "error");
  }
}

async function merge() {
  if (!window.confirm("将写入一个新资料集。请确认原项目后端已经关闭。继续？")) return;
  $("mergeBtn").disabled = true;
  hide($("resultBox"));
  try {
    const payload = await api("/api/merge", currentPayload());
    showBanner(
      $("resultBox"),
      `${payload.message} 新资料集 ID：${payload.dataset_id}。复制图片 ${payload.stats.images} 张，标注 ${payload.stats.annotations} 条。`,
      "ok",
    );
    await scan();
  } catch (error) {
    showBanner($("resultBox"), error.message, "error");
  } finally {
    $("mergeBtn").disabled = false;
  }
}

async function boot() {
  const defaults = await api("/api/defaults");
  $("projectRoot").value = defaults.project_root;
  $("externalDir").value = defaults.external_dir;
  $("scanBtn").addEventListener("click", scan);
  $("previewBtn").addEventListener("click", preview);
  $("mergeBtn").addEventListener("click", merge);
  await scan();
}

boot().catch((error) => showBanner($("pathWarnings"), error.message, "error"));
