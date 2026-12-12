from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any

from run_control import run_command

LOCAL_TOOLS = [
    {
        "type": "function",
        "name": "list_files",
        "description": "Показывает список файлов в указанной директории (или в рабочей папке проекта / домашней директории).",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Путь к папке (относительный или абсолютный, по умолчанию '.')."},
                "max_depth": {"type": "integer", "description": "Глубина обхода (1-4)."},
            },
        },
    },
    {
        "type": "function",
        "name": "read_file",
        "description": "Читает текстовый файл с номерами строк.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Путь к файлу (относительный от проекта, ~ или абсолютный)."},
                "start_line": {"type": "integer", "description": "Начальная строка (с 1)."},
                "end_line": {"type": "integer", "description": "Конечная строка."},
            },
            "required": ["path"],
        },
    },
    {
        "type": "function",
        "name": "write_file",
        "description": "Создаёт новый или полностью перезаписывает существующий файл.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Путь к файлу."},
                "content": {"type": "string", "description": "Полное содержимое файла."},
            },
            "required": ["path", "content"],
        },
    },
    {
        "type": "function",
        "name": "edit_file",
        "description": "Точечно заменяет фрагмент текста в файле (old_text -> new_text).",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Путь к файлу."},
                "old_text": {"type": "string", "description": "Точный существующий фрагмент текста (включая отступы)."},
                "new_text": {"type": "string", "description": "Новый текст на замену."},
            },
            "required": ["path", "old_text", "new_text"],
        },
    },
    {
        "type": "function",
        "name": "grep_files",
        "description": "Ищет текст или regex-паттерн по файлам директории.",
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Искомая строка или regex."},
                "path": {"type": "string", "description": "Папка для поиска (по умолчанию '.')."},
            },
            "required": ["pattern"],
        },
    },
    {
        "type": "function",
        "name": "run_command",
        "description": "Выполняет shell-команду (bash) на компьютере пользователя и возвращает stdout, stderr и код возврата.",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Команда bash для выполнения."},
                "cwd": {"type": "string", "description": "Рабочая директория (необязательно)."},
                "timeout": {"type": "integer", "description": "Таймаут в секундах (по умолчанию 30, макс 60)."},
            },
            "required": ["command"],
        },
    },
]

CODE_TOOLS = LOCAL_TOOLS
_SKIP_DIRS = {".git", "node_modules", "dist", "target", ".venv", "__pycache__"}


def _base_dir(workspace: str | None) -> Path:
    if workspace:
        ws = Path(workspace).expanduser()
        if ws.is_dir():
            return ws.resolve()
    return Path.home().resolve()


def _resolve_path(workspace: str | None, raw_path: str) -> Path:
    p = Path(raw_path.strip() or ".").expanduser()
    if p.is_absolute():
        return p.resolve()
    return (_base_dir(workspace) / p).resolve()


def execute_code_tool(workspace: str, name: str, args: dict[str, Any], *, cancel=None) -> dict[str, Any]:
    canonical = name.removeprefix("code_")
    if canonical == "grep":
        canonical = "grep_files"
    elif canonical == "run":
        canonical = "run_command"

    if canonical == "list_files":
        raw = str(args.get("path") or args.get("subpath") or ".")
        max_depth = max(1, min(int(args.get("max_depth") or 3), 4))
        base = _resolve_path(workspace, raw)
        if not base.is_dir():
            return {"ok": False, "error": f"Директория не найдена: {base}"}
        entries: list[str] = []
        for cur, dirs, files in os.walk(base):
            dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
            rel_dir = Path(cur).relative_to(base)
            depth = 0 if str(rel_dir) == "." else len(rel_dir.parts)
            if depth >= max_depth:
                dirs[:] = []
            for f in sorted(files):
                entries.append(str((Path(cur) / f).relative_to(base)))
                if len(entries) >= 250:
                    return {"ok": True, "root": str(base), "files": entries, "truncated": True}
        return {"ok": True, "root": str(base), "files": entries}

    if canonical == "read_file":
        target = _resolve_path(workspace, str(args.get("path") or ""))
        if not target.is_file():
            return {"ok": False, "error": f"Файл не найден: {target}"}
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, int(args.get("start_line") or 1))
        end = min(len(lines), int(args.get("end_line") or min(len(lines), start + 249)))
        numbered = [f"{idx}: {lines[idx - 1]}" for idx in range(start, end + 1)]
        return {
            "ok": True,
            "path": str(target),
            "total_lines": len(lines),
            "content": "\n".join(numbered)[:14000],
        }

    if canonical == "write_file":
        target = _resolve_path(workspace, str(args.get("path") or ""))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(args.get("content") or ""), encoding="utf-8")
        return {"ok": True, "path": str(target)}

    if canonical == "edit_file":
        target = _resolve_path(workspace, str(args.get("path") or ""))
        if not target.is_file():
            return {"ok": False, "error": f"Файл не найден: {target}"}
        text = target.read_text(encoding="utf-8")
        old = str(args.get("old_text") or "")
        new = str(args.get("new_text") or "")
        if not old or old not in text:
            return {"ok": False, "error": "Фрагмент old_text не найден в файле."}
        count = text.count(old)
        if count > 1:
            return {"ok": False, "error": f"Найдено {count} совпадений old_text — уточни контекст."}
        target.write_text(text.replace(old, new, 1), encoding="utf-8")
        return {"ok": True, "path": str(target)}

    if canonical == "grep_files":
        pattern = str(args.get("pattern") or "")
        raw = str(args.get("path") or args.get("subpath") or ".")
        base = _resolve_path(workspace, raw)
        if not base.is_dir():
            return {"ok": False, "error": f"Директория не найдена: {base}"}
        if shutil.which("rg"):
            cmd = ["rg", "-n", "--max-count=5", "--glob=!.git", "--glob=!node_modules", "--glob=!target", pattern, str(base)]
        else:
            try:
                matcher = re.compile(pattern)
            except re.error as exc:
                return {"ok": False, "error": f"Некорректный regex: {exc}"}
            lines = []
            for current, dirs, filenames in os.walk(base):
                dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
                for filename in filenames:
                    target = Path(current) / filename
                    try:
                        content = target.read_text(encoding="utf-8")
                    except (OSError, UnicodeError):
                        continue
                    for number, line in enumerate(content.splitlines(), 1):
                        if matcher.search(line):
                            lines.append(f"{target}:{number}:{line[:400]}")
                            if len(lines) >= 100:
                                return {"ok": True, "matches": lines, "truncated": True}
            return {"ok": True, "matches": lines}
        proc = run_command(cmd, cancel=cancel, timeout=12)
        if proc.returncode not in (0, 1):
            return {"ok": False, "error": proc.stderr[:1000]}
        lines = proc.stdout.splitlines()[:100]
        return {"ok": True, "matches": lines}

    if canonical == "run_command":
        cmd = str(args.get("command") or "").strip()
        if not cmd:
            return {"ok": False, "error": "Пустая команда."}
        cwd_raw = str(args.get("cwd") or "").strip()
        cwd = _resolve_path(workspace, cwd_raw) if cwd_raw else _base_dir(workspace)
        if not cwd.is_dir():
            cwd = _base_dir(workspace)
        timeout_s = max(1, min(int(args.get("timeout") or 30), 60))
        shell_command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd] if os.name == "nt" else ["bash", "-lc", cmd]
        proc = run_command(
            shell_command,
            cwd=str(cwd),
            cancel=cancel,
            timeout=timeout_s,
        )
        return {
            "ok": proc.returncode == 0,
            "cwd": str(cwd),
            "returncode": proc.returncode,
            "stdout": proc.stdout[:10000],
            "stderr": proc.stderr[:4000],
        }

    return {"ok": False, "error": f"unknown local tool: {name}"}
