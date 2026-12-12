from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from difflib import unified_diff
from urllib.parse import urlsplit
from pathlib import Path
from typing import Any, Callable

BACKEND_DIR = Path(__file__).resolve().parent
ROOT_DIR = BACKEND_DIR.parent

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from browser_tool import (  # noqa: E402
    browser_back,
    browser_click,
    browser_close,
    browser_open,
    browser_read,
    browser_scroll,
    browser_search,
    browser_status,
    browser_takeover,
    browser_type,
)
from state_store import load_state, save_state  # noqa: E402
from config_paths import config_dir, data_dir  # noqa: E402
from code_tools import LOCAL_TOOLS, execute_code_tool  # noqa: E402
from run_control import RunCancelled, check_cancel, provider_chunks
from connectors import (  # noqa: E402
    GITHUB_TOOLS,
    execute_github_tool,
    get_connectors,
    github_enabled,
    save_connectors,
    test_github,
)
from extensions import (  # noqa: E402
    build_extensions_prompt,
    collect_extension_tools,
    execute_extension_tool,
    get_extensions,
    save_extensions,
    test_mcp_server,
)
from memory import (  # noqa: E402
    add_memory,
    clear_memories,
    delete_memory,
    forget_matching,
    format_memory_prompt,
    list_memories,
)
from providers import (  # noqa: E402
    fetch_provider_models,
    get_model_meta,
    model_input_limit,
    list_providers,
    resolve_provider,
    save_providers,
)

MAX_TOOL_ROUNDS = 32


def _estimate_tokens(value: Any) -> int:
    wire = json.dumps(value, ensure_ascii=False, default=str)
    return (len(wire.encode("utf-8")) + 2) // 3


def _fit_history(history, budget):
    groups = []
    for message in history:
        if not isinstance(message, dict) or message.get("role") not in ("user", "assistant"):
            continue
        if message["role"] == "user":
            groups.append([])
        if groups and isinstance(message.get("text"), str) and message["text"].strip():
            groups[-1].append({"role": message["role"], "text": message["text"]})
    retained = []
    omitted = 0
    for group in reversed(groups):
        cost = _estimate_tokens(group) + 12 * len(group)
        if omitted or cost > budget:
            omitted += len(group)
        else:
            retained[:0] = group
            budget -= cost
    return retained, omitted


def _context_event(emit, *, estimate=None, actual=None, limit=None, omitted=None):
    emit({"type": "context", "input": actual if actual is not None else estimate,
          "estimated": actual is None, "limit": limit, "omitted": omitted})


def _estimate_openai(messages, tools):
    return _estimate_tokens([messages, tools]) + 12 * len(messages)


def _context_files(files):
    return [{**file, "data": "x" * 3000} if file.get("data") else file for file in files]

_CLIENT_CACHE: dict[tuple[str, str, str], Any] = {}
_CLIENT_LOCK = threading.Lock()

BASE_INSTRUCTION = (
    "Ты Hoshi — локальный десктопный AI-ассистент на Linux. Отвечай по делу, чётко и на языке пользователя.\n\n"
    "Форматирование (строго Markdown):\n"
    "- Всегда оформляй ответы чистым GitHub-Flavored Markdown: заголовки `##`/`###`, списки `-`, жирный текст `**...**`, инлайн-код `` `...` ``, блоки кода с явным языком (```` ```python ````, ```` ```bash ````, ```` ```rust ````) и Markdown-таблицы (`| col1 | col2 |`).\n"
    "- НИКОГДА не рисуй ASCII-таблицы (`+---+---+`), псевдографические рамки (`┌───┐`, `│`), или подчёркивания `===`/`---` под заголовками — используй только стандартный Markdown.\n\n"
    "Локальные файлы и терминал:\n"
    "- У тебя всегда есть инструменты для работы с файлами и командами: `run_command`, `read_file`, `write_file`, `edit_file`, `list_files`, `grep_files`. Используй их напрямую, когда нужно проверить систему, прочитать/отредактировать файл или запустить команду.\n\n"
    "Долговременная память:\n"
    "- Если пользователь сообщает важные факты о себе, системе, предпочтениях или просит запомнить — вызывай save_memory.\n"
    "- Если просит забыть или исправить старое — вызывай forget_memory.\n\n"
    "Поиск и личный браузер:\n"
    "- Для поиска в интернете используй web_search (или browser_search), затем открывай нужные страницы через browser_open.\n"
    "- Встроенный Tauri WebView-браузер поддерживает клики (browser_click), ввод текста (browser_type), скролл (browser_scroll), чтение (browser_read) и возврат (browser_back).\n"
    "- Если пользователю нужно самому войти в аккаунт или перехватить управление — вызови browser_takeover."
)

CODE_MODE_INSTRUCTION = (
    "Сейчас активен режим КОД. Относительные пути в инструментах (`read_file`, `write_file`, `edit_file`, "
    "`list_files`, `grep_files`, `run_command`) привязаны к рабочей папке проекта. "
    "Перед правками читай нужные файлы и проверяй результат командами."
)

CORE_TOOLS = [
    {
        "type": "function",
        "name": "save_memory",
        "description": "Сохраняет короткий важный факт о пользователе, его системе или предпочтениях в долговременную память.",
        "parameters": {
            "type": "object",
            "properties": {
                "fact": {"type": "string", "description": "Краткий самодостаточный факт (1 предложение)."}
            },
            "required": ["fact"],
        },
    },
    {
        "type": "function",
        "name": "forget_memory",
        "description": "Удаляет из долговременной памяти факты по ключевому запросу.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Ключевые слова факта, который нужно забыть."}
            },
            "required": ["query"],
        },
    },
    {
        "type": "function",
        "name": "web_search",
        "description": "Ищет актуальную информацию в интернете и возвращает список ссылок, заголовков и сниппетов.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Поисковый запрос."},
                "max_results": {"type": "integer", "description": "Количество результатов (по умолчанию 8)."},
            },
            "required": ["query"],
        },
    },
    {
        "type": "function",
        "name": "browser_search",
        "description": "Алиас web_search: ищет в интернете через поиск для дальнейшего открытия ссылок в браузере.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Поисковый запрос."}
            },
            "required": ["query"],
        },
    },
    {
        "type": "function",
        "name": "browser_open",
        "description": "Открывает URL во встроенном Tauri WebView-браузере Hoshi, возвращает заголовок, текст и интерактивные элементы (#0, #1...).",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "URL страницы для открытия."}
            },
            "required": ["url"],
        },
    },
    {
        "type": "function",
        "name": "browser_takeover",
        "description": "Открывает окно встроенного Tauri-браузера Hoshi на передний план, чтобы пользователь мог взять управление на себя (логин, капча, ручные действия).",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Необязательный URL для открытия в окне."}
            },
        },
    },
    {
        "type": "function",
        "name": "browser_read",
        "description": "Читает текущую открытую вкладку личного браузера (URL, текст, элементы).",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "type": "function",
        "name": "browser_click",
        "description": "Кликает по элементу на текущей странице (по индексу #0, CSS-селектору или видимому тексту).",
        "parameters": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Индекс (#0), CSS-селектор или текст элемента."}
            },
            "required": ["target"],
        },
    },
    {
        "type": "function",
        "name": "browser_type",
        "description": "Вводит текст в поле на текущей странице и при необходимости отправляет форму.",
        "parameters": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Индекс (#0), CSS-селектор или placeholder/name поля."},
                "text": {"type": "string", "description": "Текст для ввода."},
                "submit": {"type": "boolean", "description": "Отправить форму / нажать Enter."},
            },
            "required": ["target", "text"],
        },
    },
    {
        "type": "function",
        "name": "browser_scroll",
        "description": "Прокручивает текущую страницу (down, up, top, bottom).",
        "parameters": {
            "type": "object",
            "properties": {
                "direction": {"type": "string", "enum": ["down", "up", "top", "bottom"]}
            },
        },
    },
    {
        "type": "function",
        "name": "browser_back",
        "description": "Возвращается назад в истории вкладки браузера.",
        "parameters": {"type": "object", "properties": {}},
    },
]


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


def _emit_stdout(event: dict[str, Any]) -> None:
    print(json.dumps(event, ensure_ascii=False), flush=True)


def _classify_error(exc: Exception | str) -> tuple[str, str]:
    raw = str(exc).strip()
    low = raw.lower()

    if "api_key" in low or "api-ключ" in low or "unauthorized" in low or "401" in low or "403" in low or "invalid key" in low:
        return "Ошибка авторизации: проверь API-ключ провайдера.", raw
    if "429" in low or "rate limit" in low or "quota" in low or "resource_exhausted" in low:
        return "Превышен лимит запросов или квота (429). Подожди немного или смени модель.", raw
    if "503" in low or "service_unavailable" in low or "high demand" in low or "overloaded" in low:
        return "Модель временно перегружена (503). Попробуй ещё раз или выбери другую модель.", raw
    if "404" in low or "not found" in low or "does not exist" in low:
        return "Модель или адрес провайдера не найдены (404). Проверь настройки провайдера.", raw
    if "500" in low or "502" in low or "504" in low or "internal" in low:
        return "Временная ошибка на стороне сервера провайдера (5xx).", raw
    if "timeout" in low or "timed out" in low or "connect" in low or "network" in low or "dns" in low:
        return "Ошибка сети или таймаут при обращении к провайдеру.", raw
    return raw or "Неизвестная ошибка.", raw


def _resolve_effort(provider: dict[str, Any], model_id: str, requested: str | None) -> tuple[str | None, bool]:
    """Возвращает (валидный_уровень_effort_или_None, включен_ли_thinking)."""
    meta = get_model_meta(provider, model_id)
    allowed = [str(x).lower() for x in (meta.get("effortLevels") or [])]
    thinking = bool(meta.get("thinking"))

    if not allowed:
        return None, thinking

    req = (requested or "").strip().lower()
    if req == "max":
        req = "xhigh" if "xhigh" in allowed else "high"
    if req in allowed:
        return req, True

    default_eff = str(meta.get("defaultEffort") or "").lower()
    if default_eff in allowed:
        return default_eff, True
    return allowed[min(1, len(allowed) - 1)], True


def _build_system_instruction(user_text: str, chat_mode: str, workspace_path: str | None) -> str:
    parts = [BASE_INSTRUCTION]
    if chat_mode == "code":
        ws_note = f"\nТекущая рабочая директория проекта: {workspace_path}" if workspace_path else "\nРабочая папка пока не выбрана."
        parts.append(CODE_MODE_INSTRUCTION + ws_note)

    ext_prompt = build_extensions_prompt(user_text, workspace_path)
    if ext_prompt:
        parts.append(ext_prompt)

    mem_block = format_memory_prompt()
    if mem_block:
        parts.append(mem_block)

    return "\n\n".join(parts)


def _assemble_tools(
    chat_mode: str,
    workspace_path: str | None,
) -> tuple[list[dict[str, Any]], dict[str, tuple[str, Any]]]:
    tools = list(CORE_TOOLS)
    if github_enabled():
        tools.extend(GITHUB_TOOLS)
    tools.extend(LOCAL_TOOLS)
    ext_decls, ext_dispatch = collect_extension_tools(workspace_path)
    tools.extend(ext_decls)
    return tools, ext_dispatch


def _to_openai_tools(decls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": t.get("parameters") or {"type": "object", "properties": {}},
            },
        }
        for t in decls
    ]


def _format_history_prefix(history: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for msg in history:
        if not isinstance(msg, dict):
            continue
        role = "Пользователь" if msg.get("role") == "user" else "Hoshi"
        msg_text = str(msg.get("text") or "").strip()
        if msg_text:
            lines.append(f"{role}: {msg_text}")
    if not lines:
        return ""
    return "Предыдущие сообщения этого чата:\n" + "\n".join(lines) + "\n\nТекущий запрос:\n"


def _build_gemini_input(
    text: str,
    files: list[dict[str, Any]],
    history: list[dict[str, Any]] | None = None,
) -> str | list[dict[str, Any]]:
    prefix = _format_history_prefix(history) if history else ""
    effective_text = f"{prefix}{text}" if prefix else text

    if not files:
        return effective_text

    parts: list[dict[str, Any]] = []
    if prefix:
        parts.append({"type": "text", "text": prefix.rstrip()})
    for file in files:
        name = str(file.get("name") or "file")
        mime_type = str(file.get("mime_type") or "")
        data = file.get("data")
        text_content = file.get("text_content")

        if mime_type.startswith("image/") and isinstance(data, str) and data:
            parts.append({"type": "image", "mime_type": mime_type, "data": data})
        elif isinstance(text_content, str) and text_content:
            parts.append({"type": "text", "text": f"[Файл: {name}]\n{text_content}"})
        else:
            parts.append({"type": "text", "text": f"[Прикреплённый файл: {name}]"})

    if text:
        parts.append({"type": "text", "text": text})
    return parts


def _build_openai_messages(
    system_instruction: str,
    text: str,
    files: list[dict[str, Any]],
    history: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": system_instruction}]
    for msg in history:
        if not isinstance(msg, dict):
            continue
        role = "user" if msg.get("role") == "user" else "assistant"
        msg_text = str(msg.get("text") or "").strip()
        if msg_text:
            messages.append({"role": role, "content": msg_text})

    if not files:
        messages.append({"role": "user", "content": text})
        return messages

    content_parts: list[dict[str, Any]] = []
    for file in files:
        name = str(file.get("name") or "file")
        mime_type = str(file.get("mime_type") or "")
        data = file.get("data")
        text_content = file.get("text_content")
        if mime_type.startswith("image/") and isinstance(data, str) and data:
            content_parts.append({"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{data}"}})
        elif isinstance(text_content, str) and text_content:
            content_parts.append({"type": "text", "text": f"[Файл: {name}]\n{text_content}"})
        else:
            content_parts.append({"type": "text", "text": f"[Прикреплённый файл: {name}]"})

    if text:
        content_parts.append({"type": "text", "text": text})
    messages.append({"role": "user", "content": content_parts})
    return messages


def _tool_status_label(name: str, args: dict[str, Any]) -> str:
    if name in ("save_memory", "forget_memory"):
        return "обновляю память..."
    if name in ("web_search", "browser_search"):
        return f"ищу: {str(args.get('query') or '')[:32]}..."
    if name == "browser_open":
        return f"открываю {str(args.get('url') or '')[:36]}..."
    if name == "browser_takeover":
        return "открываю окно браузера..."
    if name == "browser_click":
        return "кликаю в браузере..."
    if name == "browser_type":
        return "ввожу текст в браузере..."
    if name in ("browser_read", "browser_scroll", "browser_back"):
        return "читаю страницу..."
    if name.startswith("github_"):
        return f"github: {name.removeprefix('github_')}..."
    canonical_local = name.removeprefix("code_") if name.startswith("code_") else name
    if canonical_local == "run_command":
        return f"команда: {str(args.get('command') or '')[:32]}..."
    if canonical_local == "read_file":
        return f"читаю: {str(args.get('path') or '')[:32]}..."
    if canonical_local == "write_file":
        return f"пишу: {str(args.get('path') or '')[:32]}..."
    if canonical_local == "edit_file":
        return f"правлю: {str(args.get('path') or '')[:32]}..."
    if canonical_local == "list_files":
        return f"файлы: {str(args.get('path') or '.')[:32]}..."
    if canonical_local == "grep_files":
        return f"ищу в коде: {str(args.get('pattern') or '')[:28]}..."
    if name.startswith("code_"):
        return f"код: {name.removeprefix('code_')}..."
    if name.startswith("mcp_"):
        return f"mcp: {name}..."
    if name == "use_skill":
        return f"скил @{args.get('name', '')}..."
    return f"выполняю {name}..."


def _execute_tool(
    name: str,
    args: dict[str, Any],
    *,
    workspace_path: str | None,
    ext_dispatch: dict[str, tuple[str, Any]],
    cancel=None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    effects: dict[str, Any] = {}
    try:
        check_cancel(cancel)
        if name == "save_memory":
            fact = str(args.get("fact") or "").strip()
            if not fact:
                return {"ok": False, "error": "fact is required"}, effects
            entry = add_memory(fact)
            effects["memory_updated"] = True
            return {"ok": True, "saved": entry["text"]}, effects

        if name == "forget_memory":
            query = str(args.get("query") or "").strip()
            removed = forget_matching(query)
            if removed:
                effects["memory_updated"] = True
            return {"ok": True, "removed_count": len(removed), "removed": removed}, effects

        if name in ("web_search", "browser_search"):
            return browser_search(str(args.get("query") or ""), int(args.get("max_results") or 8)), effects
        if name == "browser_open":
            res = browser_open(str(args.get("url") or ""))
            if res.get("url"):
                effects["browser_url"] = res["url"]
            return res, effects
        if name == "browser_takeover":
            res = browser_takeover(args.get("url"), visible=True)
            if res.get("url"):
                effects["browser_url"] = res["url"]
            return res, effects
        if name == "browser_read":
            res = browser_read()
            if res.get("url"):
                effects["browser_url"] = res["url"]
            return res, effects
        if name == "browser_click":
            res = browser_click(str(args.get("target") or ""))
            if res.get("url"):
                effects["browser_url"] = res["url"]
            return res, effects
        if name == "browser_type":
            res = browser_type(
                str(args.get("target") or ""),
                str(args.get("text") or ""),
                bool(args.get("submit", False)),
            )
            if res.get("url"):
                effects["browser_url"] = res["url"]
            return res, effects
        if name == "browser_scroll":
            return browser_scroll(str(args.get("direction") or "down")), effects
        if name == "browser_back":
            res = browser_back()
            if res.get("url"):
                effects["browser_url"] = res["url"]
            return res, effects

        if name.startswith("github_"):
            return execute_github_tool(name, args), effects

        if name in ("list_files", "read_file", "write_file", "edit_file", "grep_files", "run_command") or name.startswith("code_"):
            return execute_code_tool(workspace_path or "", name, args, cancel=cancel), effects

        if name in ext_dispatch:
            return execute_extension_tool(ext_dispatch[name], args, cancel=cancel), effects

        return {"ok": False, "error": f"unknown tool: {name}"}, effects
    except RunCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}, effects


def _dispatch_tool(name, args, *, activity_id, emit, workspace_path, ext_dispatch, cancel):
    check_cancel(cancel)
    args_valid = isinstance(args, dict)
    args = args if args_valid else {}
    local = name.removeprefix("code_")
    target = str(args.get("path") or args.get("query") or "")[:500]
    if name == "browser_open" and args.get("url"):
        try:
            target = urlsplit(str(args["url"])[:4000]).hostname or ""
        except ValueError:
            target = ""
    label = _tool_status_label(name, {}) if local != "run_command" else "Команда в терминале"
    if local in {"read_file", "write_file", "edit_file", "list_files"}:
        label = {"read_file": "Чтение файла", "write_file": "Запись файла",
                 "edit_file": "Правка файла", "list_files": "Список файлов"}[local]
    else:
        label = {"web_search": "Поиск в интернете", "browser_search": "Поиск в интернете",
                 "browser_open": "Открытие страницы", "grep_files": "Поиск по файлам"}.get(name, label.rstrip(".: "))
    emit({"type": "tool_start", "id": activity_id, "name": name, "label": label, "target": target})
    res, effects = (_execute_tool(name, args, workspace_path=workspace_path,
                                  ext_dispatch=ext_dispatch, cancel=cancel)
                    if args_valid else ({"ok": False, "error": "Некорректные аргументы инструмента."}, {}))
    check_cancel(cancel)
    preview = ""
    if res.get("ok") and local == "edit_file":
        diff = unified_diff(str(args.get("old_text", ""))[:8000].splitlines(),
                            str(args.get("new_text", ""))[:8000].splitlines(), n=2)
        preview = "\n".join(diff)[:6000]
    elif res.get("ok") and local == "write_file":
        preview = f"Строк записано: {len(str(args.get('content') or '').splitlines())}"
    elif not res.get("ok") and "returncode" in res:
        preview = f"Код выхода: {res['returncode']}"
    emit({"type": "tool_end", "id": activity_id, "ok": res.get("ok") is not False,
          "preview": preview})
    if effects.get("memory_updated"):
        emit({"type": "memory_updated"})
    if effects.get("browser_url"):
        emit({"type": "browser_used", "url": effects["browser_url"]})
    return res


def _parse_chat_payload(payload_raw: str) -> tuple[dict[str, Any] | None, str | None]:
    _load_dotenv(BACKEND_DIR / ".env")
    _load_dotenv(ROOT_DIR / ".env")

    try:
        data = json.loads(payload_raw) if payload_raw else {}
    except json.JSONDecodeError as exc:
        return None, f"Невалидный JSON payload: {exc}"

    if not isinstance(data, dict):
        return None, "Payload должен быть JSON-объектом."

    text = str(data.get("text") or "").strip()
    files = data.get("files") if isinstance(data.get("files"), list) else []
    if not text and not files:
        return None, "Пустой запрос."

    return data, None


def _get_gemini_client(provider: dict[str, Any]):
    from google import genai

    api_key = provider.get("apiKey") or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError("Не задан GEMINI_API_KEY. Укажи ключ в настройках провайдера или в .env.")

    base_url = provider.get("baseUrl") or ""
    cache_key = ("gemini", base_url, api_key)
    with _CLIENT_LOCK:
        client = _CLIENT_CACHE.get(cache_key)
        if client is None:
            options = {"timeout": 120_000}
            if base_url:
                options["base_url"] = base_url
            client = genai.Client(api_key=api_key, http_options=options)
            _CLIENT_CACHE[cache_key] = client
        return client


def _get_openai_client(provider: dict[str, Any]):
    from openai import OpenAI

    base_url = provider.get("baseUrl") or ""
    if not base_url:
        raise ValueError(f"Для провайдера «{provider.get('name')}» не указан Base URL.")
    api_key = provider.get("apiKey") or "ollama"
    cache_key = ("openai", base_url, api_key)
    with _CLIENT_LOCK:
        client = _CLIENT_CACHE.get(cache_key)
        if client is None:
            client = OpenAI(base_url=base_url, api_key=api_key, timeout=120.0)
            _CLIENT_CACHE[cache_key] = client
        return client


def _extract_thought_summary_text(delta: Any) -> str:
    content = getattr(delta, "content", None)
    if content is None:
        return ""
    if isinstance(content, list):
        return "".join(
            getattr(part, "text", "") or ""
            for part in content
            if getattr(part, "type", None) == "text"
        )
    if getattr(content, "type", None) == "text" or hasattr(content, "text"):
        return getattr(content, "text", "") or ""
    return ""


def _extract_gemini_text_and_thought(interaction: Any) -> tuple[str, str]:
    thought_chunks: list[str] = []
    text_chunks: list[str] = []

    for step in getattr(interaction, "steps", None) or []:
        stype = getattr(step, "type", None)
        if stype == "thought":
            for part in getattr(step, "summary", None) or []:
                if getattr(part, "text", None):
                    thought_chunks.append(part.text)
        elif stype == "model_output":
            for part in getattr(step, "content", None) or []:
                if getattr(part, "type", None) == "text" and getattr(part, "text", None):
                    text_chunks.append(part.text)

    out_text = getattr(interaction, "output_text", None) or "".join(text_chunks)
    return out_text, "".join(thought_chunks)


class _ThinkTagSplitter:
    def __init__(self) -> None:
        self.in_think = False
        self.buf = ""

    def feed(self, chunk: str) -> list[tuple[str, str]]:
        self.buf += chunk
        out: list[tuple[str, str]] = []
        while self.buf:
            tag = "</think>" if self.in_think else "<think>"
            idx = self.buf.find(tag)
            if idx != -1:
                before = self.buf[:idx]
                if before:
                    out.append(("thought" if self.in_think else "text", before))
                self.buf = self.buf[idx + len(tag):]
                self.in_think = not self.in_think
                continue

            partial = 0
            for k in range(min(len(tag) - 1, len(self.buf)), 0, -1):
                if self.buf.endswith(tag[:k]):
                    partial = k
                    break
            emit_len = len(self.buf) - partial
            if emit_len > 0:
                out.append(("thought" if self.in_think else "text", self.buf[:emit_len]))
                self.buf = self.buf[emit_len:]
            break
        return out

    def flush(self) -> list[tuple[str, str]]:
        if not self.buf:
            return []
        kind = "thought" if self.in_think else "text"
        rest = self.buf
        self.buf = ""
        return [(kind, rest)]


def _stream_gemini_turn(
    client: Any,
    *,
    model_id: str,
    system_instruction: str,
    generation_config: dict[str, Any] | None,
    tools: list[dict[str, Any]],
    turn_input: Any,
    previous_interaction_id: str | None,
    emit: Callable[[dict[str, Any]], None],
    cancel_event: threading.Event | None,
    context_limit: int | None = None,
) -> tuple[str | None, list[dict[str, Any]]]:
    kwargs: dict[str, Any] = {
        "model": model_id,
        "input": turn_input,
        "system_instruction": system_instruction,
        "tools": tools,
        "stream": True,
    }
    if generation_config:
        kwargs["generation_config"] = generation_config
    if previous_interaction_id:
        kwargs["previous_interaction_id"] = previous_interaction_id

    current_id = None
    calls_by_index: dict[int, dict[str, Any]] = {}
    status = None
    usage = None

    stream = provider_chunks(lambda: client.interactions.create(**kwargs), cancel_event)
    try:
        for event in stream:
            if cancel_event and cancel_event.is_set():
                break

            ev_type = getattr(event, "event_type", None)
            if ev_type == "interaction.created":
                inter = getattr(event, "interaction", None)
                if inter and getattr(inter, "id", None):
                    current_id = inter.id

            elif ev_type == "step.start":
                step = getattr(event, "step", None)
                if getattr(step, "type", None) == "function_call":
                    raw_args = getattr(step, "arguments", None)
                    calls_by_index[getattr(event, "index", 0)] = {
                        "id": getattr(step, "id", None),
                        "name": getattr(step, "name", None),
                        "args_obj": raw_args if isinstance(raw_args, dict) else None,
                        "args_chunks": [],
                    }

            elif ev_type == "step.delta":
                delta = getattr(event, "delta", None)
                if not delta:
                    continue
                d_type = getattr(delta, "type", None)
                if d_type == "text":
                    chunk = getattr(delta, "text", None)
                    if chunk:
                        emit({"type": "delta", "text": chunk})
                elif d_type == "thought_summary":
                    thought_chunk = _extract_thought_summary_text(delta)
                    if thought_chunk:
                        emit({"type": "thought_delta", "text": thought_chunk})
                elif d_type == "arguments_delta":
                    idx = getattr(event, "index", 0)
                    entry = calls_by_index.get(idx)
                    arg_chunk = getattr(delta, "arguments", None)
                    if entry is not None and arg_chunk:
                        entry["args_chunks"].append(arg_chunk)

            elif ev_type == "interaction.completed":
                inter = getattr(event, "interaction", None)
                status = getattr(inter, "status", None) or "completed"
                usage = getattr(inter, "usage", None) or usage
                if inter and getattr(inter, "id", None):
                    current_id = inter.id

            elif ev_type == "step.stop":
                usage = getattr(event, "usage", None) or usage

            elif ev_type == "error":
                raise RuntimeError(str(getattr(event, "error", None) or "stream error"))
    finally:
        close_fn = getattr(stream, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:  # noqa: BLE001
                pass

    check_cancel(cancel_event)
    if status not in ("completed", "requires_action"):
        raise RuntimeError(f"Ответ Gemini прерван: {status or 'поток закрыт без завершения'}.")
    actual = getattr(usage, "total_input_tokens", None)
    if actual is not None:
        _context_event(emit, actual=actual, limit=context_limit)

    parsed_calls: list[dict[str, Any]] = []
    for idx in sorted(calls_by_index):
        entry = calls_by_index[idx]
        args = entry["args_obj"] or {}
        if entry["args_chunks"]:
            try:
                loaded = json.loads("".join(entry["args_chunks"]))
                args = loaded
            except json.JSONDecodeError:
                args = None
        if entry["id"] and entry["name"]:
            parsed_calls.append({"id": entry["id"], "name": entry["name"], "arguments": args})

    if (parsed_calls and not current_id) or (status == "requires_action" and not parsed_calls):
        raise RuntimeError("Gemini вернул неполный вызов инструмента.")
    return current_id, parsed_calls


def _stream_openai_chat(
    provider: dict[str, Any],
    model_id: str,
    effort: str | None,
    text: str,
    files: list[dict[str, Any]],
    history: list[dict[str, Any]],
    sys_prompt: str,
    workspace_path: str | None,
    tools: list[dict[str, Any]],
    ext_dispatch: dict[str, tuple[str, Any]],
    emit: Callable[[dict[str, Any]], None],
    cancel_event: threading.Event | None,
    context_limit: int | None,
    omitted: int,
) -> None:
    client = _get_openai_client(provider)
    messages = _build_openai_messages(sys_prompt, text, files, history)
    oai_tools = _to_openai_tools(tools)
    include_usage = True

    for round_index in range(MAX_TOOL_ROUNDS + 1):
        if cancel_event and cancel_event.is_set():
            emit({"type": "cancelled"})
            return

        splitter = _ThinkTagSplitter()
        tool_calls_acc: dict[int, dict[str, Any]] = {}
        assistant_text_parts: list[str] = []
        reasoning_parts: list[str] = []
        finish = None
        actual = None

        req_kwargs: dict[str, Any] = {
            "model": model_id,
            "messages": messages,
            "stream": True,
        }
        if oai_tools and round_index < MAX_TOOL_ROUNDS:
            req_kwargs["tools"] = oai_tools
        if effort:
            req_kwargs["reasoning_effort"] = effort

        if include_usage:
            req_kwargs["stream_options"] = {"include_usage": True}
        if round_index == MAX_TOOL_ROUNDS:
            messages.append({"role": "user", "content": "Лимит инструментов достигнут. Подведи итог выполненной работы и явно укажи, что осталось."})
        estimate_messages = [
            {**msg, "content": [
                {"type": "image_url", "image_url": {"url": "x" * 3000}} if part.get("type") == "image_url" else part
                for part in msg["content"]
            ]} if isinstance(msg.get("content"), list) else msg for msg in messages
        ]
        _context_event(emit, estimate=_estimate_openai(estimate_messages, req_kwargs.get("tools", [])),
                       limit=context_limit, omitted=omitted)

        def open_stream():
            nonlocal include_usage, effort
            while True:
                try:
                    return client.chat.completions.create(**req_kwargs)
                except Exception as exc:
                    error = str(exc).lower()
                    if "stream_options" in req_kwargs and ("stream_options" in error or "include_usage" in error):
                        req_kwargs.pop("stream_options")
                        include_usage = False
                    elif "reasoning_effort" in req_kwargs and "reasoning_effort" in error:
                        req_kwargs.pop("reasoning_effort")
                        effort = None
                    else:
                        raise

        stream = provider_chunks(open_stream, cancel_event)
        try:
            for chunk in stream:
                if cancel_event and cancel_event.is_set():
                    break
                count = getattr(getattr(chunk, "usage", None), "prompt_tokens", None)
                if count is not None:
                    actual = count
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                finish = getattr(choices[0], "finish_reason", None) or finish
                delta = getattr(choices[0], "delta", None)
                if delta is None:
                    continue

                extra = getattr(delta, "model_extra", None) or {}
                reasoning = (
                    getattr(delta, "reasoning_content", None)
                    or getattr(delta, "reasoning", None)
                    or extra.get("reasoning_content")
                    or extra.get("reasoning")
                )
                if reasoning:
                    reasoning_parts.append(str(reasoning))
                    emit({"type": "thought_delta", "text": str(reasoning)})

                content = getattr(delta, "content", None)
                if content:
                    for kind, piece in splitter.feed(str(content)):
                        if kind == "thought":
                            emit({"type": "thought_delta", "text": piece})
                        else:
                            assistant_text_parts.append(piece)
                            emit({"type": "delta", "text": piece})

                for tc in getattr(delta, "tool_calls", None) or []:
                    idx = getattr(tc, "index", 0)
                    acc = tool_calls_acc.setdefault(idx, {"id": "", "name": "", "arguments": []})
                    if getattr(tc, "id", None):
                        acc["id"] = tc.id
                    fn = getattr(tc, "function", None)
                    if fn:
                        if getattr(fn, "name", None):
                            acc["name"] = fn.name
                        if getattr(fn, "arguments", None):
                            acc["arguments"].append(fn.arguments)
        finally:
            close_fn = getattr(stream, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:  # noqa: BLE001
                    pass

        if cancel_event and cancel_event.is_set():
            emit({"type": "cancelled"})
            return

        if actual is not None:
            _context_event(emit, actual=actual, limit=context_limit, omitted=omitted)
        if finish not in ("stop", "tool_calls", "function_call"):
            raise RuntimeError(f"Ответ модели прерван: {finish or 'поток закрыт без завершения'}.")

        for kind, piece in splitter.flush():
            if kind == "thought":
                emit({"type": "thought_delta", "text": piece})
            else:
                assistant_text_parts.append(piece)
                emit({"type": "delta", "text": piece})

        if not tool_calls_acc:
            if finish != "stop" or not "".join(assistant_text_parts).strip():
                raise RuntimeError("Провайдер завершил шаг без текста и без вызовов инструментов.")
            break
        if round_index == MAX_TOOL_ROUNDS:
            raise RuntimeError("Исчерпан лимит шагов инструментов.")

        ordered = [tool_calls_acc[i] for i in sorted(tool_calls_acc)]
        messages.append(
            {
                "role": "assistant",
                "content": "".join(assistant_text_parts) or None,
                "tool_calls": [
                    {
                        "id": tc["id"] or f"call_{i}",
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": "".join(tc["arguments"]) or "{}"},
                    }
                    for i, tc in enumerate(ordered)
                ],
                **({"reasoning_content": "".join(reasoning_parts)}
                   if reasoning_parts and "deepseek" in model_id.lower() else {}),
            }
        )

        for i, tc in enumerate(ordered):
            if cancel_event and cancel_event.is_set():
                emit({"type": "cancelled"})
                return
            raw_args = "".join(tc["arguments"]) or "{}"
            try:
                args = json.loads(raw_args)
            except json.JSONDecodeError:
                args = None

            res = _dispatch_tool(tc["name"], args, activity_id=f"{round_index}-{i}", emit=emit,
                                 workspace_path=workspace_path, ext_dispatch=ext_dispatch, cancel=cancel_event)

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc["id"] or f"call_{i}",
                    "content": json.dumps(res, ensure_ascii=False),
                }
            )

    emit({"type": "done", "interaction_id": None, "model": model_id,
          "limited": round_index == MAX_TOOL_ROUNDS})


def handle_chat_stream_worker(
    payload_raw: str,
    *,
    emit: Callable[[dict[str, Any]], None] = _emit_stdout,
    cancel_event: threading.Event | None = None,
) -> None:
    data, err = _parse_chat_payload(payload_raw)
    if err or data is None:
        emit({"type": "error", "error": err or "Неверный запрос", "details": err or ""})
        return

    text = str(data.get("text") or "").strip()
    files = [file for file in data["files"] if isinstance(file, dict)] if isinstance(data.get("files"), list) else []
    history = data.get("history") if isinstance(data.get("history"), list) else []
    chat_mode = str(data.get("chatMode") or "chat").lower()
    workspace_path = str(data.get("workspacePath") or "").strip() or None
    prev_id = data.get("previousInteractionId")
    prev_id = prev_id.strip() if isinstance(prev_id, str) and prev_id.strip() else None

    try:
        check_cancel(cancel_event)
        provider, model_id = resolve_provider(data.get("providerId"), data.get("model"))
        resolved_effort, thinking_enabled = _resolve_effort(provider, model_id, data.get("effort"))
        context_limit = model_input_limit(get_model_meta(provider, model_id))
        tools, ext_dispatch = _assemble_tools(chat_mode, workspace_path)
        sys_prompt = _build_system_instruction(text, chat_mode, workspace_path)
        base_estimate = _estimate_tokens([sys_prompt, tools, text, _context_files(files)])
        budget = min((context_limit or 32768) * 3 // 4, 96000)
        history, omitted = _fit_history(history, max(0, budget - base_estimate))
        if provider["kind"] == "openai":
            _stream_openai_chat(
                provider,
                model_id,
                resolved_effort,
                text,
                files,
                history,
                sys_prompt,
                workspace_path,
                tools,
                ext_dispatch,
                emit,
                cancel_event,
                context_limit,
                omitted,
            )
            return

        client = _get_gemini_client(provider)
        gen_cfg: dict[str, Any] = {}
        if resolved_effort:
            gen_cfg["thinking_level"] = resolved_effort
        if thinking_enabled:
            gen_cfg["thinking_summaries"] = "auto"

        transcript_seen = False
        estimate = base_estimate + _estimate_tokens(history)
        _context_event(emit, estimate=estimate, limit=context_limit, omitted=omitted if not prev_id else 0)

        def gemini_emit(event):
            nonlocal transcript_seen
            if event["type"] == "delta" and event.get("text", "").strip():
                transcript_seen = True
            emit(event)

        try:
            current_id, pending_calls = _stream_gemini_turn(
                client,
                model_id=model_id,
                system_instruction=sys_prompt,
                generation_config=gen_cfg or None,
                tools=tools,
                turn_input=_build_gemini_input(text, files, None if prev_id else history),
                previous_interaction_id=prev_id,
                emit=gemini_emit,
                cancel_event=cancel_event,
                context_limit=context_limit,
            )
        except Exception as exc:  # noqa: BLE001
            check_cancel(cancel_event)
            error = str(exc).lower()
            if not prev_id or transcript_seen or not ("interaction" in error and ("not found" in error or "expired" in error or "404" in error)):
                raise
            _context_event(emit, estimate=estimate, limit=context_limit, omitted=omitted)
            current_id, pending_calls = _stream_gemini_turn(
                client,
                model_id=model_id,
                system_instruction=sys_prompt,
                generation_config=gen_cfg or None,
                tools=tools,
                turn_input=_build_gemini_input(text, files, history),
                previous_interaction_id=None,
                emit=gemini_emit,
                cancel_event=cancel_event,
                context_limit=context_limit,
            )

        for round_index in range(MAX_TOOL_ROUNDS):
            if cancel_event and cancel_event.is_set():
                emit({"type": "cancelled"})
                return
            if not pending_calls or not current_id:
                break

            results_input: list[dict[str, Any]] = []
            for i, call in enumerate(pending_calls):
                if cancel_event and cancel_event.is_set():
                    emit({"type": "cancelled"})
                    return
                res = _dispatch_tool(call["name"], call["arguments"], activity_id=f"{round_index}-{i}",
                                     emit=emit, workspace_path=workspace_path, ext_dispatch=ext_dispatch,
                                     cancel=cancel_event)

                results_input.append(
                    {
                        "type": "function_result",
                        "name": call["name"],
                        "call_id": call["id"],
                        "result": json.dumps(res, ensure_ascii=False),
                    }
                )

            estimate += _estimate_tokens([pending_calls, results_input])
            _context_event(emit, estimate=estimate, limit=context_limit)
            current_id, pending_calls = _stream_gemini_turn(
                client,
                model_id=model_id,
                system_instruction=sys_prompt,
                generation_config=gen_cfg or None,
                tools=tools if round_index + 1 < MAX_TOOL_ROUNDS else [],
                turn_input=results_input,
                previous_interaction_id=current_id,
                emit=gemini_emit,
                cancel_event=cancel_event,
                context_limit=context_limit,
            )

        if cancel_event and cancel_event.is_set():
            emit({"type": "cancelled"})
        elif pending_calls:
            raise RuntimeError("Исчерпан лимит шагов инструментов.")
        elif not transcript_seen:
            raise RuntimeError("Gemini завершил запрос без текста ответа.")
        else:
            emit({"type": "done", "interaction_id": current_id, "model": model_id,
                  "limited": round_index + 1 == MAX_TOOL_ROUNDS})
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, RunCancelled) or (cancel_event and cancel_event.is_set()):
            emit({"type": "cancelled"})
            return
        friendly, details = _classify_error(exc)
        emit({"type": "error", "error": friendly, "details": details})


def _handle_chat(payload_raw: str) -> dict[str, Any]:
    events: list[dict[str, Any]] = []
    handle_chat_stream_worker(payload_raw, emit=events.append)
    text_parts: list[str] = []
    thought_parts: list[str] = []
    interaction_id = None
    model = None
    for ev in events:
        t = ev.get("type")
        if t == "error":
            return {
                "ok": False,
                "backend": "python",
                "error": ev.get("error"),
                "details": ev.get("details", ""),
            }
        if t == "delta":
            text_parts.append(str(ev.get("text") or ""))
        elif t == "thought_delta":
            thought_parts.append(str(ev.get("text") or ""))
        elif t in ("meta", "done"):
            if ev.get("interaction_id"):
                interaction_id = ev["interaction_id"]
            if ev.get("model"):
                model = ev["model"]
    return {
        "ok": True,
        "backend": "python",
        "text": "".join(text_parts),
        "thought": "".join(thought_parts),
        "interaction_id": interaction_id,
        "model": model,
    }


def _pick_folder() -> dict[str, Any]:
    for cmd in (
        ["kdialog", "--getexistingdirectory", str(Path.home())],
        ["zenity", "--file-selection", "--directory", "--title=Выбери папку проекта"],
    ):
        if shutil.which(cmd[0]):
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode == 0 and proc.stdout.strip():
                return {"ok": True, "path": proc.stdout.strip()}
            return {"ok": False, "cancelled": True}
    return {"ok": False, "error": "Установи kdialog/zenity или введи путь вручную."}


def _handle_memory(action: str, payload_raw: str) -> dict[str, Any]:
    try:
        data = json.loads(payload_raw) if payload_raw else {}
    except json.JSONDecodeError:
        data = {}

    if action == "memory_list":
        return {"ok": True, "items": list_memories()}
    if action == "memory_add":
        fact = str(data.get("text") or "").strip() if isinstance(data, dict) else ""
        if not fact:
            return {"ok": False, "error": "Пустой текст памяти"}
        entry = add_memory(fact)
        return {"ok": True, "item": entry, "items": list_memories()}
    if action == "memory_delete":
        mem_id = str(data.get("id") or "") if isinstance(data, dict) else ""
        return {"ok": delete_memory(mem_id), "items": list_memories()}
    if action == "memory_clear":
        removed = clear_memories()
        return {"ok": True, "removed": removed, "items": []}
    return {"ok": False, "error": f"unknown memory action: {action}"}


def _handle_providers(action: str, payload_raw: str) -> dict[str, Any]:
    _load_dotenv(BACKEND_DIR / ".env")
    _load_dotenv(ROOT_DIR / ".env")
    try:
        data = json.loads(payload_raw) if payload_raw else {}
    except json.JSONDecodeError:
        data = {}

    if action == "providers_list":
        return {"ok": True, "items": list_providers(mask_keys=True)}
    if action == "providers_save":
        items = data.get("items") if isinstance(data, dict) else None
        return {"ok": True, "items": save_providers(items)}
    if action == "providers_fetch_models":
        if not isinstance(data, dict):
            data = {}
        try:
            return fetch_provider_models(
                provider_id=data.get("providerId"),
                kind=data.get("kind"),
                base_url=data.get("baseUrl"),
                api_key=data.get("apiKey"),
            )
        except Exception as exc:  # noqa: BLE001
            friendly, _ = _classify_error(exc)
            return {"ok": False, "error": friendly}
    return {"ok": False, "error": f"unknown providers action: {action}"}


def _handle_extensions(action: str, payload_raw: str) -> dict[str, Any]:
    try:
        data = json.loads(payload_raw) if payload_raw else {}
    except json.JSONDecodeError:
        data = {}

    if action == "extensions_get":
        ws = data.get("workspacePath") if isinstance(data, dict) else None
        return {"ok": True, "extensions": get_extensions(ws)}
    if action == "extensions_save":
        return {"ok": True, "extensions": save_extensions(data)}
    if action == "mcp_test":
        if not isinstance(data, dict):
            data = {}
        return test_mcp_server(server_id=data.get("id"), server_cfg=data.get("server"))
    return {"ok": False, "error": f"unknown extensions action: {action}"}


def _handle_connectors(action: str, payload_raw: str) -> dict[str, Any]:
    try:
        data = json.loads(payload_raw) if payload_raw else {}
    except json.JSONDecodeError:
        data = {}

    if action == "connectors_get":
        return {"ok": True, "connectors": get_connectors(mask_secrets=True)}
    if action == "connectors_save":
        return {"ok": True, "connectors": save_connectors(data)}
    if action == "connector_test":
        cid = str(data.get("id") or "github") if isinstance(data, dict) else "github"
        if cid == "github":
            return test_github()
        return {"ok": False, "error": f"unknown connector: {cid}"}
    return {"ok": False, "error": f"unknown connectors action: {action}"}


def _handle_browser_mgmt(action: str, payload_raw: str) -> dict[str, Any]:
    try:
        data = json.loads(payload_raw) if payload_raw else {}
    except json.JSONDecodeError:
        data = {}
    if action == "browser_status":
        return browser_status()
    if action == "browser_close":
        return browser_close()
    if action == "browser_takeover":
        visible = bool(data.get("visible", True)) if isinstance(data, dict) else True
        url = data.get("url") if isinstance(data, dict) else None
        return browser_takeover(url=url, visible=visible)
    return {"ok": False, "error": f"unknown browser action: {action}"}


def handle(action: str, payload: str) -> dict[str, Any]:
    if action == "ping":
        return {"ok": True, "backend": "python", "echo": payload}
    if action == "chat":
        return _handle_chat(payload)
    if action == "pick_folder":
        return _pick_folder()
    if action == "state_load":
        try:
            current = load_state()
            return {"ok": True, "exists": current is not None, "state": current}
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            return {"ok": False, "error": f"Не удалось прочитать состояние Hoshi: {exc}"}
    if action == "storage_paths":
        return {"ok": True, "configDir": str(config_dir()), "dataDir": str(data_dir())}
    if action == "state_save":
        try:
            data = json.loads(payload) if payload else {}
            save_state(data.get("state") if isinstance(data, dict) else None)
            return {"ok": True}
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            return {"ok": False, "error": f"Не удалось сохранить состояние Hoshi: {exc}"}
    if action.startswith("memory_"):
        return _handle_memory(action, payload)
    if action.startswith("providers_"):
        return _handle_providers(action, payload)
    if action.startswith("extensions_") or action == "mcp_test":
        return _handle_extensions(action, payload)
    if action.startswith("connectors_") or action == "connector_test":
        return _handle_connectors(action, payload)
    if action.startswith("browser_"):
        return _handle_browser_mgmt(action, payload)
    return {"ok": False, "backend": "python", "error": f"unknown action: {action}"}


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "ping"
    payload = sys.argv[2] if len(sys.argv) > 2 else ""
    if action == "chat_stream":
        handle_chat_stream_worker(payload, emit=_emit_stdout)
    else:
        _emit_stdout(handle(action, payload))
