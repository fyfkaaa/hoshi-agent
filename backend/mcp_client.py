from __future__ import annotations

import json
import os
import shlex
import subprocess
from typing import Any

import httpx


def _build_env(extra: dict[str, Any] | None) -> dict[str, str]:
    env = os.environ.copy()
    if isinstance(extra, dict):
        for k, v in extra.items():
            if k:
                env[str(k)] = str(v)
    return env


def _parse_args(raw_args: Any) -> list[str]:
    if isinstance(raw_args, list):
        return [str(x) for x in raw_args if str(x).strip()]
    if isinstance(raw_args, str) and raw_args.strip():
        return shlex.split(raw_args)
    return []


class _StdioMCP:
    def __init__(self, command: str, args: list[str], env: dict[str, str]) -> None:
        self.proc = subprocess.Popen(
            [command, *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
        )
        self._next_id = 1

    def __enter__(self) -> _StdioMCP:
        return self

    def __exit__(self, *_: Any) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=1.5)
        except Exception:  # noqa: BLE001
            try:
                self.proc.kill()
            except OSError:
                pass

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        assert self.proc.stdin is not None
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        assert self.proc.stdin is not None and self.proc.stdout is not None
        req_id = self._next_id
        self._next_id += 1
        msg = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

        for _ in range(100):
            line = self.proc.stdout.readline()
            if not line:
                err = self.proc.stderr.read() if self.proc.stderr else ""
                raise RuntimeError(f"MCP-сервер закрыл поток: {err.strip() or 'EOF'}")
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if data.get("id") == req_id:
                if "error" in data and data["error"] is not None:
                    raise RuntimeError(str(data["error"]))
                return data.get("result") or {}
        raise RuntimeError(f"Таймаут ответа от MCP-метода {method}")


def _http_rpc(url: str, method: str, params: dict[str, Any] | None = None) -> Any:
    resp = httpx.post(
        url,
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        timeout=15.0,
    )
    resp.raise_for_status()
    data = resp.json()
    if "error" in data and data["error"] is not None:
        raise RuntimeError(str(data["error"]))
    return data.get("result") or {}


def list_server_tools(server: dict[str, Any]) -> list[dict[str, Any]]:
    """Подключается к MCP-серверу (stdio или http) и возвращает список его тулзов."""
    transport = str(server.get("transport") or ("http" if server.get("url") else "stdio")).lower()

    if transport == "http":
        url = str(server.get("url") or "").strip()
        if not url:
            raise ValueError("Не указан URL для HTTP MCP-сервера.")
        _http_rpc(
            url,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "hoshi", "version": "0.1.0"},
            },
        )
        res = _http_rpc(url, "tools/list", {})
        return list(res.get("tools") or [])

    command = str(server.get("command") or "").strip()
    if not command:
        raise ValueError("Не указана команда запуска stdio MCP-сервера.")
    args = _parse_args(server.get("args"))
    env = _build_env(server.get("env"))

    with _StdioMCP(command, args, env) as client:
        client.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "hoshi", "version": "0.1.0"},
            },
        )
        client.notify("notifications/initialized")
        res = client.request("tools/list", {})
        return list(res.get("tools") or [])


def call_server_tool(server: dict[str, Any], tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Вызывает конкретный инструмент на MCP-сервере."""
    transport = str(server.get("transport") or ("http" if server.get("url") else "stdio")).lower()

    if transport == "http":
        url = str(server.get("url") or "").strip()
        res = _http_rpc(url, "tools/call", {"name": tool_name, "arguments": arguments})
    else:
        command = str(server.get("command") or "").strip()
        args = _parse_args(server.get("args"))
        env = _build_env(server.get("env"))
        with _StdioMCP(command, args, env) as client:
            client.request(
                "initialize",
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "hoshi", "version": "0.1.0"},
                },
            )
            client.notify("notifications/initialized")
            res = client.request("tools/call", {"name": tool_name, "arguments": arguments})

    content = res.get("content")
    if isinstance(content, list):
        texts = [
            str(part.get("text"))
            for part in content
            if isinstance(part, dict) and part.get("type") == "text" and part.get("text")
        ]
        if texts:
            return {"ok": not res.get("isError", False), "output": "\n".join(texts)}
    return {"ok": not res.get("isError", False), "result": res}
