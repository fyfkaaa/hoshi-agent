from __future__ import annotations

import json
import sys
import threading
import uuid
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app  # noqa: E402
import browser_tool  # noqa: E402

# Предзагружаем тяжёлые SDK один раз при старте тёплого воркера
try:
    import google.genai  # noqa: F401
    import openai  # noqa: F401
except Exception:  # noqa: BLE001
    pass

_STDOUT_LOCK = threading.Lock()
_CANCELS_LOCK = threading.Lock()
_CANCELS: dict[str, threading.Event] = {}

_BROWSER_LOCK = threading.Lock()
_BROWSER_WAITERS: dict[str, threading.Event] = {}
_BROWSER_RESULTS: dict[str, dict[str, Any]] = {}


def _write_line(obj: dict[str, Any]) -> None:
    line = json.dumps(obj, ensure_ascii=False)
    with _STDOUT_LOCK:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


def _tauri_browser_call(op: str, args: dict[str, Any]) -> dict[str, Any]:
    """Синхронно вызывает операцию встроенного Tauri WebView браузера через stdin/stdout IPC."""
    call_id = f"br-{uuid.uuid4().hex[:10]}"
    ev = threading.Event()
    with _BROWSER_LOCK:
        _BROWSER_WAITERS[call_id] = ev

    _write_line({"browser_cmd": {"call_id": call_id, "op": op, "args": args}})
    if not ev.wait(timeout=25.0):
        with _BROWSER_LOCK:
            _BROWSER_WAITERS.pop(call_id, None)
        return {"ok": False, "error": f"Таймаут встроенного браузера Tauri ({op})."}

    with _BROWSER_LOCK:
        res = _BROWSER_RESULTS.pop(call_id, None)
    if isinstance(res, dict):
        return res
    return {"ok": False, "error": "Некорректный ответ встроенного браузера."}


browser_tool.set_tauri_bridge(_tauri_browser_call)


def _run_job(req_id: str, action: str, payload: str, cancel_event: threading.Event) -> None:
    try:
        if action == "chat_stream":
            _write_line({"request_id": req_id, "event": {"type": "started"}})
            app.handle_chat_stream_worker(
                payload,
                emit=lambda ev: _write_line({"request_id": req_id, "event": ev}),
                cancel_event=cancel_event,
            )
        else:
            res = app.handle(action, payload)
            _write_line({"request_id": req_id, "result": res})
    except Exception as exc:  # noqa: BLE001
        if action == "chat_stream":
            _write_line({"request_id": req_id, "event": {"type": "error", "error": str(exc), "details": str(exc)}})
        else:
            _write_line({"request_id": req_id, "result": {"ok": False, "error": str(exc)}})
    finally:
        with _CANCELS_LOCK:
            _CANCELS.pop(req_id, None)


def main() -> None:
    _write_line({"type": "ready"})
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(msg, dict):
            continue

        cmd = msg.get("cmd")
        if cmd == "cancel":
            req_id = str(msg.get("request_id") or "")
            with _CANCELS_LOCK:
                ev = _CANCELS.get(req_id)
                if ev is not None:
                    ev.set()
            continue

        if cmd == "browser_res":
            call_id = str(msg.get("call_id") or "")
            res = msg.get("result")
            with _BROWSER_LOCK:
                if call_id in _BROWSER_WAITERS:
                    _BROWSER_RESULTS[call_id] = res if isinstance(res, dict) else {"ok": False, "error": str(res)}
                    _BROWSER_WAITERS.pop(call_id).set()
            continue

        req_id = str(msg.get("id") or "")
        action = str(msg.get("action") or "ping")
        payload = str(msg.get("payload") or "")
        if not req_id:
            continue

        cancel_event = threading.Event()
        with _CANCELS_LOCK:
            _CANCELS[req_id] = cancel_event

        t = threading.Thread(
            target=_run_job,
            args=(req_id, action, payload, cancel_event),
            daemon=True,
        )
        t.start()


if __name__ == "__main__":
    main()
