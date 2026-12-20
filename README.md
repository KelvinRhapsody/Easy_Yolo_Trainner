# Easy YOLO Trainer

本地运行的 YOLO 目标检测半自动标注与训练台。上传图片或影片，在浏览器里标框，一键训练，再用训好的权重做预标注，改完继续训练，最后下载 `.pt` 与 `.onnx`。

前后端分开：标注和训练状态在网页上操作，抽帧、数据集整理、Ultralytics 训练和模型导出在 Python 服务里完成。

## 能做什么

- 按固定帧率或画面变化，把影片切成图片。每一段影片单独进一个文件夹，标注和训练都可以切换文件夹。
- 在画布上画矩形、多边形、圆形、线段和点。训练导出时一律转成外接矩形，写成 YOLO 标签。
- 滚轮缩放、空格拖动，光标带十字虚线。
- 用已完成的权重对当前文件夹里未确认的图片批量预标注。虚线框单击后变成实线。
- 快捷键可以改，方案保存在本地数据库里。
- 已确认的图片可以归档。归档后图片仍留在归档库里，可以查看、重标、删除，也可以在训练页直接选来训练。原来的工作文件夹、未确认的帧和原始影片会被删除，并留下一条日志。

## 架构

```text
浏览器 (Next.js :3000)
    │  /api 反向代理
    ▼
FastAPI (:8000)
    ├── SQLite          资料集、文件夹、标注、训练版本、快捷键
    ├── OpenCV / FFmpeg 抽帧
    └── Ultralytics     训练、预标注、ONNX 导出
```

| 层 | 技术 |
| --- | --- |
| 前端 | Next.js 14、React 18、Canvas |
| 后端 | FastAPI、SQLAlchemy、Pydantic |
| 视觉 | OpenCV、可选 FFmpeg、Ultralytics、PyTorch |
| 导出 | `.pt`、`.onnx` |

图片和框的权威数据在 SQLite。训练前才会把已确认样本整理成 Ultralytics 目录（`images/`、`labels/`、`data.yaml`）。形状的原始点写在标注记录里，YOLO 标签只用外接框。

## 环境

- Windows 10 或更高版本（脚本按 PowerShell 编写）
- Python 3.10 或以上
- Node.js 18 或以上
- 可选：FFmpeg。装了之后，固定帧率抽帧优先用它，并会处理旋转信息。没有则用 OpenCV
- 可选：NVIDIA GPU。训练页可以把装置选成 CPU

## 快速开始

双击仓库根目录的 `start.bat`。

脚本会检查 Python、Node，以及后端虚拟环境和前端 `node_modules` 里的依赖。缺了就安装，装完再查一次。插件仍缺时不会启动服务。第一次安装会下载 PyTorch，需要几分钟。

通过之后会打开两个窗口：

- 后端 <http://127.0.0.1:8000> ，接口文档 <http://127.0.0.1:8000/docs>
- 前端 <http://localhost:3000>

8000 或 3000 已经有进程时不会再开一份。

手动启动：

```powershell
cd backend
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

```powershell
cd frontend
npm install
npm run dev
```

`run.py` 关闭了热重载。训练线程跑在这个进程里，改代码触发重载会把训练打断。

## 使用流程

1. 在首页建立资料集和验证集比例。
2. 进入资料页，建立类别。图片可直接多选上传。影片也支持一次选多个：先上传，再调 FPS 或场景变化和张数上限，最后点「确认开始切片」。
3. 影片切出来的图会进入以文件名命名的文件夹。标注页和训练页用同一个文件夹选择，选中后会记在浏览器里。
4. 在标注页画形状。只有点「保存并下一张」或快捷键保存之后，图片状态才变成「已确认」，才会进入训练集。
5. 有一版成功的权重之后，可以对当前文件夹做批量预标注。虚线是模型结果，单击变成实线，再保存才纳入训练。
6. 在训练页选择文件夹、预训练模型和轮数，开始训练。完成后下载 `.pt` 或 `.onnx`。
7. 资料页对一个标完的文件夹执行「归档」。已确认的图片进入归档库，原文件夹删除并记日志。训练页的「归档训练集」里可以直接选用这批图。

只有一张已确认图片时，它会同时放进 train 和 val，方便先跑通。多张图片按资料集上的验证集比例、用图片 id 稳定切分。

删除类别后，下一次训练会把剩下的类别重新编成从 0 开始的连续编号。旧权重仍按训练当时的类别对照做预标注。

## 标注操作

| 操作 | 做法 |
| --- | --- |
| 矩形、圆、线 | 选工具后拖拽 |
| 多边形 | 单击加点，靠近起点、双击或 Enter 闭合；Backspace 撤销一点，Esc 取消 |
| 点 | 单击 |
| 移动 | 拖动形状 |
| 改矩形大小 | 拖四个角 |
| 改多边形顶点 | 拖顶点 |
| 采纳 AI 框 | 单击虚线形状 |
| 缩放 | 滚轮，或快捷键 |
| 平移 | 按住空格拖动，或鼠标中键拖动 |
| 换图 | 左右方向键。有未保存修改时会先保存 |

默认快捷键可以在标注页的「快捷键」里改掉，写入后端数据库。

| 动作 | 默认键 |
| --- | --- |
| 保存 | Ctrl+S |
| 上一张 / 下一张 | ← / → |
| 删除选中 | Delete |
| 本图虚线改实线 | Enter |
| 矩形 / 多边形 / 圆 / 线 / 点 | R / G / C / L / P |
| 放大 / 缩小 / 重置 | = / - / 0 |
| 批量预标注 | B |
| 类别 1–9 | 1–9 |

## 目录

```text
backend/
  app/                 FastAPI 应用
    routers/           资料集、媒体、训练接口
    services/          抽帧、YOLO 目录、训练、预标注、存档
  data/                运行时数据，不进版本库
    app.db
    datasets/          原图与整理后的 YOLO 目录
    uploads/           原始影片
    runs/              Ultralytics 中间产物
    exports/           可下载的 best.pt / best.onnx
    archives/          存档 zip
  tests/
frontend/
  app/                 首页、资料、标注、训练
  components/          画布标注器、快捷键面板
Tools/
  DatasetMergeTool/    合并外部标注资料集，生成新的资料集
start.bat              一键自检并启动
```

## 接口

完整列表以 <http://127.0.0.1:8000/docs> 为准。常用的有：

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| GET | `/api/health` | OpenCV、Ultralytics、ONNX、FFmpeg 是否可用 |
| POST | `/api/datasets` | 建立资料集 |
| GET | `/api/datasets/{id}/folders` | 文件夹列表 |
| POST | `/api/datasets/{id}/images` | 上传图片，字段名 `files` |
| POST | `/api/datasets/{id}/videos` | 上传影片并抽帧 |
| PUT | `/api/images/{id}/annotations` | 保存整张图的形状，`confirm: true` 时纳入训练集 |
| POST | `/api/datasets/{id}/train` | 开始训练。`folder_id` 为空则使用全部已确认图片 |
| GET | `/api/datasets/{id}/runs` | 版本、进度、日志 |
| GET | `/api/runs/{id}/download?fmt=pt` | 下载权重 |
| GET | `/api/runs/{id}/download?fmt=onnx` | 下载 ONNX |
| POST | `/api/datasets/{id}/prelabel` | 预标注。可带 `folder_id` |
| PUT | `/api/settings/hotkeys` | 保存快捷键方案 |
| POST | `/api/folders/{id}/archive` | 归档已确认图片，删除原资料夹并写日志 |
| DELETE | `/api/folders/{id}` | 删除一个归档及其图片，并写日志 |
| GET | `/api/datasets/{id}/archive-logs` | 归档与删除日志 |

允许的预训练权重：`yolo11n.pt`、`yolo11s.pt`、`yolov8n.pt`、`yolov8s.pt`。第一次训练会从 Ultralytics 下载对应文件。

## 测试

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
```

测试覆盖资料集、标注写入、YOLO 标签，以及在安装了 OpenCV 时的抽帧。不包含真正的神经网络训练。

## 常见问题

- **页面连不上接口**：先看后端窗口是否停在 `Uvicorn running on http://127.0.0.1:8000`。
- **训练提示未安装 ultralytics**：在 `backend` 的虚拟环境里重新执行 `pip install -r requirements.txt`，或再跑一次 `start.bat`。
- **没有显卡**：训练页装置选 CPU，batch 调小，模型用 `yolo11n.pt`。
- **ONNX 失败但 pt 还在**：日志里有原因。装好 `onnx` 后可以在版本列表里重新导出。
- **影片抽不出来**：换成 mp4，或执行 `winget install Gyan.FFmpeg` 后重开终端。场景模式用 OpenCV，可能忽略旋转元数据；需要转正时用固定 FPS 并安装 FFmpeg。
- **服务重启后训练变成失败**：训练线程随进程结束。重新开始一次即可。
- **归档之后原图没了**：未确认的帧和原始影片会被删掉。已确认的图片在归档库里，资料页和训练页都能打开。
