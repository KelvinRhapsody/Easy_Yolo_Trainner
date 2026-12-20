"""Local web UI for DatasetMergeTool. Standard library only."""

from __future__ import annotations

import json
import mimetypes
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from merge_tool import (
    DEFAULT_EXTERNAL_DIR,
    MergeError,
    default_external_dir,
    default_project_root,
    merge_datasets,
    save_settings,
    scan_all,
    build_preview,
)

TOOL_DIR = Path(__file__).resolve().parent
WEB_DIR = TOOL_DIR / "web"
HOST = "127.0.0.1"
PORT = 8765


def _json_body(handler: BaseHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length") or 0)
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    if not raw:
        return {}
    payload = json.loads(raw.decode("utf-8"))
    return payload if isinstance(payload, dict) else {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A003
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/defaults":
            self._send_json(
                200,
                {
                    "project_root": str(default_project_root()),
                    "external_dir": str(default_external_dir()),
                    "tool_dir": str(TOOL_DIR),
                    "default_external_dir": str(DEFAULT_EXTERNAL_DIR),
                },
            )
            return
        relative = "index.html" if parsed.path in {"/", "/index.html"} else parsed.path.lstrip("/")
        target = (WEB_DIR / relative).resolve()
        if WEB_DIR not in target.parents and target != WEB_DIR:
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        if not target.exists() or not target.is_file():
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if target.suffix == ".js":
            content_type = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            content_type = "text/html; charset=utf-8"
        self._send(200, target.read_bytes(), content_type)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        try:
            payload = _json_body(self)
            project = payload.get("project_root") or None
            external = payload.get("external_dir") or None
            if parsed.path == "/api/scan":
                result = scan_all(project, external)
                save_settings({
                    "project_root": result["local"]["project_root"],
                    "external_dir": result["external"]["external_dir"],
                })
                self._send_json(200, {"ok": True, **result})
                return
            if parsed.path == "/api/preview":
                scan = scan_all(project, external)
                preview = build_preview(scan, list(payload.get("keys") or []), str(payload.get("name") or ""))
                self._send_json(200, {"ok": True, "preview": preview, "scan": scan})
                return
            if parsed.path == "/api/merge":
                result = merge_datasets(
                    list(payload.get("keys") or []),
                    str(payload.get("name") or ""),
                    str(payload.get("description") or ""),
                    project,
                    external,
                )
                self._send_json(200, result)
                return
            self._send_json(404, {"ok": False, "error": "not found"})
        except MergeError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
        except Exception as exc:  # pragma: no cover - unexpected failures stay visible in the UI
            self._send_json(500, {"ok": False, "error": str(exc)})


def main() -> None:
    DEFAULT_EXTERNAL_DIR.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}"
    print(f"DatasetMergeTool 已启动：{url}")
    print("合并前请先关掉原项目后端窗口。")
    threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
