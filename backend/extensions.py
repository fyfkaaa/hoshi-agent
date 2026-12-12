from __future__ import annotations

import json
import os
import re
from run_control import run_command
import time
import uuid
from pathlib import Path
from typing import Any

from mcp_client import call_server_tool, list_server_tools
from config_paths import config_file, data_dir, legacy_data_dir


def _hoshi_data_dir() -> Path:
    return data_dir()


def extensions_file_path() -> Path:
    return config_file("extensions.json", "extensions.json")


def _default_extensions() -> dict[str, Any]:
    return {
        "instructions": "",
        "skills": [],
        "custom_tools": [],
        "mcp_servers": [],
        "plugins": [],
    }


def _read_raw() -> dict[str, Any]:
    path = extensions_file_path()
    base = _default_extensions()
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                for key in base:
                    if key in loaded and type(loaded[key]) is type(base[key]):
                        base[key] = loaded[key]
        except (OSError, json.JSONDecodeError):
            pass
    return base


def _parse_skill_md(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    name = path.parent.name
    desc = ""
    body = raw
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", raw, re.DOTALL)
    if m:
        fm, body = m.group(1), m.group(2)
        for line in fm.splitlines():
            if line.startswith("name:"):
                name = line.split(":", 1)[1].strip().strip("\"'")
            elif line.startswith("description:"):
                desc = line.split(":", 1)[1].strip().strip("\"'")
    return {
        "id": f"disk-{name}",
        "name": name,
        "description": desc or f"Локальный скил ({path.parent.name})",
        "prompt": body.strip(),
        "enabled": True,
        "source": str(path),
        "readonly": True,
    }


def _scan_disk_skills(workspace_path: str | None = None) -> list[dict[str, Any]]:
    roots = [_hoshi_data_dir() / "skills", legacy_data_dir() / "skills"]
    if workspace_path:
        ws = Path(workspace_path)
        for folder in (".agents/skills", ".agent/skills"):
            roots.append(ws / folder)

    found: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for skill_md in sorted(root.glob("*/SKILL.md")):
            parsed = _parse_skill_md(skill_md)
            if parsed and parsed["name"] not in seen_names:
                seen_names.add(parsed["name"])
                found.append(parsed)
    return found


def _scan_disk_plugins() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    roots = [_hoshi_data_dir() / "plugins", legacy_data_dir() / "plugins"]
    seen: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for manifest in sorted(root.glob("*/plugin.json")):
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            pdir = manifest.parent
            plugin_id = str(data.get("id") or pdir.name)
            if plugin_id in seen:
                continue
            seen.add(plugin_id)
            plugin_skills = []
            for s_md in sorted((pdir / "skills").glob("*/SKILL.md")) if (pdir / "skills").is_dir() else []:
                parsed = _parse_skill_md(s_md)
                if parsed:
                    plugin_skills.append(parsed)
            found.append({
                "id": f"disk-plugin-{plugin_id}",
                "name": str(data.get("name") or pdir.name),
                "description": str(data.get("description") or ""),
                "enabled": bool(data.get("enabled", True)),
                "skills": plugin_skills,
                "custom_tools": data.get("custom_tools") or [],
                "mcp_servers": data.get("mcp_servers") or [],
                "readonly": True,
                "source": str(pdir),
            })
    return found


def get_extensions(workspace_path: str | None = None) -> dict[str, Any]:
    data = _read_raw()
    disk_skills = _scan_disk_skills(workspace_path)
    disk_plugins = _scan_disk_plugins()

    user_skills = [s for s in data["skills"] if isinstance(s, dict) and not s.get("readonly")]
    user_plugins = [p for p in data["plugins"] if isinstance(p, dict) and not p.get("readonly")]

    return {
        "instructions": str(data.get("instructions") or ""),
        "skills": user_skills + disk_skills,
        "custom_tools": [t for t in data["custom_tools"] if isinstance(t, dict)],
        "mcp_servers": [m for m in data["mcp_servers"] if isinstance(m, dict)],
        "plugins": user_plugins + disk_plugins,
    }


def save_extensions(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("extensions payload must be an object")

    current = _read_raw()
    if "instructions" in raw:
        current["instructions"] = str(raw["instructions"] or "")

    for key in ("skills", "custom_tools", "mcp_servers", "plugins"):
        if key in raw and isinstance(raw[key], list):
            cleaned = []
            for item in raw[key]:
                if not isinstance(item, dict) or item.get("readonly"):
                    continue
                copy = dict(item)
                if not copy.get("id"):
                    copy["id"] = f"{key[:4]}-{int(time.time() * 1000)}-{uuid.uuid4().hex[:5]}"
                cleaned.append(copy)
            current[key] = cleaned

    path = extensions_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)
    return get_extensions()


def test_mcp_server(server_id: str | None = None, server_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    data = _read_raw()
    target = server_cfg
    if target is None and server_id:
        for srv in data["mcp_servers"]:
            if srv.get("id") == server_id:
                target = srv
                break
    if not target:
        return {"ok": False, "error": "MCP-сервер не найден."}

    try:
        tools = list_server_tools(target)
        simplified = [
            {
                "name": t.get("name"),
                "description": t.get("description") or "",
                "inputSchema": t.get("inputSchema") or {"type": "object", "properties": {}},
            }
            for t in tools
            if t.get("name")
        ]
        if server_id:
            for srv in data["mcp_servers"]:
                if srv.get("id") == server_id:
                    srv["cachedTools"] = simplified
            save_extensions(data)
        return {"ok": True, "tools": simplified, "extensions": get_extensions()}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


def _active_skills(workspace_path: str | None = None) -> list[dict[str, Any]]:
    ext = get_extensions(workspace_path)
    items = [s for s in ext["skills"] if s.get("enabled", True)]
    for pl in ext["plugins"]:
        if not pl.get("enabled", True):
            continue
        for s in pl.get("skills") or []:
            if isinstance(s, dict) and s.get("enabled", True):
                items.append(s)
    return items


def _active_custom_tools(workspace_path: str | None = None) -> list[dict[str, Any]]:
    ext = get_extensions(workspace_path)
    items = [t for t in ext["custom_tools"] if t.get("enabled", True)]
    for pl in ext["plugins"]:
        if not pl.get("enabled", True):
            continue
        for t in pl.get("custom_tools") or []:
            if isinstance(t, dict) and t.get("enabled", True):
                items.append(t)
    return items


def _active_mcp_servers(workspace_path: str | None = None) -> list[dict[str, Any]]:
    ext = get_extensions(workspace_path)
    items = [m for m in ext["mcp_servers"] if m.get("enabled", True)]
    for pl in ext["plugins"]:
        if not pl.get("enabled", True):
            continue
        for m in pl.get("mcp_servers") or []:
            if isinstance(m, dict) and m.get("enabled", True):
                items.append(m)
    return items


def build_extensions_prompt(user_text: str, workspace_path: str | None = None) -> str:
    """Формирует блок пользовательских инструкций и активных скилов для system_instruction."""
    ext = get_extensions(workspace_path)
    sections: list[str] = []

    instr = str(ext.get("instructions") or "").strip()
    if instr:
        sections.append(f"Пользовательские инструкции:\n{instr}")

    skills = _active_skills(workspace_path)
    if skills:
        mentioned = set(re.findall(r"@([A-Za-z0-9._-]+)", user_text or ""))
        active_prompts: list[str] = []
        catalog_lines: list[str] = []
        for s in skills:
            name = str(s.get("name") or "").strip()
            desc = str(s.get("description") or "").strip()
            catalog_lines.append(f"- @{name}: {desc}")
            if name in mentioned and s.get("prompt"):
                active_prompts.append(f"### Активированный скил @{name}\n{s['prompt']}")

        sections.append(
            "Доступные скилы (можешь вызывать use_skill при необходимости):\n" + "\n".join(catalog_lines)
        )
        if active_prompts:
            sections.append("\n\n".join(active_prompts))

    return "\n\n".join(sections)


def collect_extension_tools(
    workspace_path: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, tuple[str, Any]]]:
    """Возвращает (список tool declarations, dispatch_map) для скилов, кастомных тулзов и MCP."""
    decls: list[dict[str, Any]] = []
    dispatch: dict[str, tuple[str, Any]] = {}

    skills = _active_skills(workspace_path)
    if skills:
        decls.append(
            {
                "type": "function",
                "name": "use_skill",
                "description": "Загружает полную инструкцию скила по его имени.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Имя скила (без @)."}
                    },
                    "required": ["name"],
                },
            }
        )
        dispatch["use_skill"] = ("skill", skills)

    for tool in _active_custom_tools(workspace_path):
        raw_name = re.sub(r"[^A-Za-z0-9_]", "_", str(tool.get("name") or "custom_tool")).strip("_")
        if not raw_name:
            continue
        tname = f"custom_{raw_name}" if not raw_name.startswith("custom_") else raw_name
        params_raw = tool.get("parameters") or {"type": "object", "properties": {}}
        if isinstance(params_raw, str):
            try:
                params_raw = json.loads(params_raw)
            except json.JSONDecodeError:
                params_raw = {"type": "object", "properties": {}}
        if not isinstance(params_raw, dict):
            params_raw = {"type": "object", "properties": {}}

        decls.append(
            {
                "type": "function",
                "name": tname,
                "description": str(tool.get("description") or f"Пользовательский инструмент {raw_name}"),
                "parameters": params_raw,
            }
        )
        dispatch[tname] = ("custom", tool)

    for srv in _active_mcp_servers(workspace_path):
        srv_slug = re.sub(r"[^A-Za-z0-9_]", "_", str(srv.get("name") or srv.get("id") or "mcp")).lower()
        cached = srv.get("cachedTools")
        if not isinstance(cached, list) or not cached:
            try:
                cached = [
                    {
                        "name": t.get("name"),
                        "description": t.get("description") or "",
                        "inputSchema": t.get("inputSchema") or {"type": "object", "properties": {}},
                    }
                    for t in list_server_tools(srv)
                    if t.get("name")
                ]
                srv["cachedTools"] = cached
            except Exception:  # noqa: BLE001
                cached = []

        for mtool in cached:
            mname = str(mtool.get("name") or "").strip()
            if not mname:
                continue
            fn_name = f"mcp_{srv_slug}_{re.sub(r'[^A-Za-z0-9_]', '_', mname)}"[:60]
            schema = mtool.get("inputSchema") or {"type": "object", "properties": {}}
            decls.append(
                {
                    "type": "function",
                    "name": fn_name,
                    "description": str(mtool.get("description") or f"MCP {srv.get('name')}: {mname}"),
                    "parameters": schema,
                }
            )
            dispatch[fn_name] = ("mcp", (srv, mname))

    return decls, dispatch


def execute_extension_tool(
    dispatch_entry: tuple[str, Any],
    args: dict[str, Any],
    *, cancel=None,
) -> dict[str, Any]:
    kind, payload = dispatch_entry

    if kind == "skill":
        req_name = str(args.get("name") or "").lstrip("@").strip().lower()
        for s in payload:
            if str(s.get("name") or "").strip().lower() == req_name:
                return {"ok": True, "name": s["name"], "prompt": s.get("prompt") or ""}
        return {"ok": False, "error": f"Скил {req_name!r} не найден."}

    if kind == "custom":
        cmd = str(payload.get("command") or "").strip()
        if not cmd:
            return {"ok": False, "error": "Для кастомного инструмента не задана команда."}
        rendered = cmd
        for k, v in args.items():
            rendered = rendered.replace(f"{{{{{k}}}}}", str(v))
        env = os.environ.copy()
        env["HOSHI_TOOL_ARGS"] = json.dumps(args, ensure_ascii=False)
        proc = run_command(
            rendered,
            shell=True,
            cancel=cancel,
            timeout=20,
            env=env,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout[:6000],
            "stderr": proc.stderr[:2000],
        }

    if kind == "mcp":
        srv, tool_name = payload
        return call_server_tool(srv, tool_name, args)

    return {"ok": False, "error": f"unknown extension kind: {kind}"}
