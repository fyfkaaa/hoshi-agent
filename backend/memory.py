from __future__ import annotations

import json
import os
import time
import uuid
from config_paths import config_file
from pathlib import Path
from typing import Any

MAX_MEMORIES = 200


def memory_file_path() -> Path:
    return config_file("memory.json", "memory.json")


def _read_raw() -> list[dict[str, Any]]:
    path = memory_file_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict) and item.get("text")]
    except (OSError, json.JSONDecodeError):
        pass
    return []


def _write_raw(items: list[dict[str, Any]]) -> None:
    path = memory_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(items[-MAX_MEMORIES:], ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def list_memories() -> list[dict[str, Any]]:
    """Возвращает все сохранённые факты (новые сверху)."""
    return list(reversed(_read_raw()))


def add_memory(fact: str) -> dict[str, Any]:
    """Сохраняет факт в долговременную память с дедупликацией."""
    cleaned = " ".join(fact.strip().split())
    if not cleaned:
        raise ValueError("Пустой факт не может быть сохранён.")

    items = _read_raw()
    norm = cleaned.lower()
    for existing in items:
        if str(existing.get("text", "")).strip().lower() == norm:
            return existing

    entry = {
        "id": f"mem-{int(time.time() * 1000)}-{uuid.uuid4().hex[:6]}",
        "text": cleaned,
        "created_at": time.strftime("%Y-%m-%d %H:%M"),
    }
    items.append(entry)
    _write_raw(items)
    return entry


def delete_memory(memory_id: str) -> bool:
    """Удаляет факт по ID."""
    items = _read_raw()
    filtered = [item for item in items if item.get("id") != memory_id]
    if len(filtered) == len(items):
        return False
    _write_raw(filtered)
    return True


def forget_matching(query: str) -> list[str]:
    """Удаляет факты, совпадающие с поисковым запросом."""
    q = " ".join(query.strip().lower().split())
    if not q:
        return []

    tokens = [tok for tok in q.split() if len(tok) >= 2]
    items = _read_raw()
    kept: list[dict[str, Any]] = []
    removed: list[str] = []

    for item in items:
        text = str(item.get("text", ""))
        low = text.lower()
        matches = q in low or (tokens and all(tok in low for tok in tokens))
        if matches:
            removed.append(text)
        else:
            kept.append(item)

    if removed:
        _write_raw(kept)
    return removed


def clear_memories() -> int:
    """Полностью очищает долговременную память."""
    items = _read_raw()
    count = len(items)
    if count:
        _write_raw([])
    return count


def format_memory_prompt() -> str:
    """Формирует блок долговременной памяти для system_instruction."""
    items = _read_raw()
    if not items:
        return ""
    lines = "\n".join(f"- {item['text']}" for item in items[-50:])
    return f"Долговременная память (учитывай в ответах):\n{lines}"
