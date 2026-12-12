from __future__ import annotations

import json
import os
import threading
from typing import Any

from config_paths import config_file

_LOCK = threading.Lock()


def state_file_path():
    return config_file("state.json")


def load_state() -> dict[str, Any] | None:
    path = state_file_path()
    if not path.is_file():
        return None
    with _LOCK:
        data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Файл состояния должен содержать JSON-объект.")
    return data


def save_state(state: Any) -> None:
    if not isinstance(state, dict):
        raise ValueError("Состояние Hoshi должно быть JSON-объектом.")
    path = state_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    content = json.dumps(state, ensure_ascii=False, indent=2)
    with _LOCK:
        try:
            temporary.write_text(content, encoding="utf-8")
            os.chmod(temporary, 0o600)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
