"""检查虚拟环境里训练平台要导入的套件。缺任何一个就以退出码 1 结束。"""

from __future__ import annotations

import importlib

# 发行套件名 -> 实际 import 名称
REQUIRED = (
    ("fastapi", "fastapi"),
    ("uvicorn", "uvicorn"),
    ("sqlalchemy", "sqlalchemy"),
    ("pydantic", "pydantic"),
    ("python-multipart", "multipart"),
    ("opencv-python-headless", "cv2"),
    ("pillow", "PIL"),
    ("pyyaml", "yaml"),
    ("torch", "torch"),
    ("ultralytics", "ultralytics"),
    ("onnx", "onnx"),
    ("onnxslim", "onnxslim"),
)


def main() -> int:
    missing: list[str] = []
    for distribution, module_name in REQUIRED:
        try:
            importlib.import_module(module_name)
        except Exception:
            missing.append(distribution)
            print(f"MISSING {distribution}")
        else:
            print(f"OK {distribution}")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
