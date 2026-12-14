from __future__ import annotations

import threading

_lock = threading.Lock()
_keys: set[str] = set()
_cancel: set[str] = set()


def spawn(key: str, target, args: tuple = ()) -> None:
    with _lock:
        if key in _keys:
            raise RuntimeError("相同任务已在执行")
        _keys.add(key)

    def _run() -> None:
        try:
            target(*args)
        finally:
            with _lock:
                _keys.discard(key)
                _cancel.discard(key)

    threading.Thread(target=_run, daemon=True).start()


def is_running(key: str) -> bool:
    with _lock:
        return key in _keys


def request_cancel(key: str) -> None:
    with _lock:
        _cancel.add(key)


def is_cancelled(key: str) -> bool:
    with _lock:
        return key in _cancel
