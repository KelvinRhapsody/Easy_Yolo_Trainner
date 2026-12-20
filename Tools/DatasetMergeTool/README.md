# Dataset Merge Tool

独立工具，用来把别人标注好的资料集和你本机项目里的资料集合并成**一个新的资料集**。原项目代码和已有资料集都不会被改写。合并完成后，你可以在原来的 YOLO 标注训练平台里打开这个新资料集，继续查看、修改标注并训练。

## 它做什么

1. 扫描本机指定的 `ExternalData` 目录，找出别人给你的资料集。
2. 扫描你本机原项目里已有的资料集。
3. 让你勾选一个或多个资料集，来源可以是外部数据，也可以是本机数据。
4. 你给新资料集起名后，工具会复制图片、文件夹、类别和标注，写入本机数据库。
5. 原来的资料集、原来的图片和原来的标注都保持原样。

同名类别会按名称合并，不区分大小写。例如一边是 `car`、一边是 `Car`，新资料集里只保留一个类别。文件夹会改名为 `来源资料集 / 原文件夹名`，避免互相覆盖。每张图片和每条标注都会换成新的 ID，所以不会和旧资料集冲突。

多边形、圆形、线段、点这些原始形状会一起带过来。只有外部数据是 YOLO 的 `images/`、`labels/`、`data.yaml` 时，才会还原成矩形框。

## 目录

```text
Tools/DatasetMergeTool/
  start.bat              启动网页工具
  start.ps1
  server.py              本地网页服务，端口 8765
  merge_tool.py          扫描与合并核心，也可命令行使用
  web/                   操作界面
  ExternalData/          把别人的数据放这里
  tests/test_merge.py
  backups/               每次合并前自动备份本机数据库
```

本工具放在 `Yolo_for_traning/Tools/DatasetMergeTool`。默认把上两级目录当作原项目根目录，也就是 `Yolo_for_traning`。也可以在界面里改成本机实际路径。

## 别人需要交给你什么

请对方先关掉他们那边的后端，再复制整个运行数据目录：

```text
backend/data/app.db
backend/data/app.db-wal      （如果有）
backend/data/app.db-shm      （如果有）
backend/data/datasets/
```

把这些放进 `ExternalData`，例如：

```text
ExternalData/partner/backend/data/app.db
ExternalData/partner/backend/data/datasets/
```

如果对方只导出了 YOLO 目录，也可以放入带 `data.yaml` 的文件夹。这种数据能继续训练，也能改矩形框，但原来的多边形顶点不会保留。

更具体的投放说明见 `ExternalData/HOW_TO_DROP.txt`。

## 使用前

1. 先启动过一次原项目，确保本机已经有 `backend/data/app.db`。
2. **合并前关掉原项目后端窗口。** 数据库正在被原项目写入时，工具会拒绝合并。
3. 本工具只用 Python 标准库。优先使用原项目的 `backend/.venv`，没有的话使用系统里的 Python 3.10+。

## 启动

双击 `start.bat`，浏览器会打开：

```text
http://127.0.0.1:8765
```

操作顺序：

1. 确认本机原项目目录和 `ExternalData` 目录。
2. 点击「扫描资料集」。
3. 在「本机项目」和「ExternalData」里勾选至少一个资料集。
4. 填写新资料集名称，可先预览类别和数量。
5. 点击「合并并保存为新资料集」。
6. 重新启动原项目，首页会出现这个新资料集。打开后可以继续标注、归档和训练。

## 命令行

```powershell
cd Tools\DatasetMergeTool
py -3 merge_tool.py scan
py -3 merge_tool.py preview --name 合并车辆 --select local:local:xxxxxxxxxxxxxxxx --select external:yyyyyyyyyyyy:zzzzzzzzzzzzzzzz
py -3 merge_tool.py merge --name 合并车辆 --select local:local:xxxxxxxxxxxxxxxx
```

`--select` 使用扫描结果里的 `key`。至少提供一个。

## 合并规则

| 项目 | 处理方式 |
| --- | --- |
| 已有资料集 | 只读，不改名、不删图、不改标注 |
| 新资料集 | 新建 ID，写入本机 `app.db` 和 `backend/data/datasets/<新ID>/` |
| 图片 | 按原来的 `raw` / `archive` 位置复制 |
| 标注状态 | 保留未标注、预标注、已确认 |
| 类别 | 按名称合并，重新分配本机类别 ID 和 YOLO 序号 |
| 训练记录 / 预标注任务 / 原始影片 | 不复制。新资料集可以重新训练 |
| 失败 | 回滚数据库，并删除未完成的新资料集目录 |

合并前会把本机 `app.db` 备份到 `backups/`。

## 测试

```powershell
cd Tools\DatasetMergeTool
py -3 -m unittest tests.test_merge
```

测试在临时目录里进行，不会写入原项目。
