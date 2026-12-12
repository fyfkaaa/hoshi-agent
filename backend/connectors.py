from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import httpx
from config_paths import config_file

DEFAULT_CONNECTORS: dict[str, Any] = {
    "github": {
        "id": "github",
        "name": "GitHub",
        "enabled": False,
        "token": "",
        "defaultOwner": "",
    }
}


def connectors_file_path() -> Path:
    return config_file("connectors.json", "connectors.json")


def _read_raw() -> dict[str, Any]:
    path = connectors_file_path()
    data = {"github": dict(DEFAULT_CONNECTORS["github"])}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("github"), dict):
                data["github"].update(loaded["github"])
        except (OSError, json.JSONDecodeError):
            pass
    return data


def get_connectors(mask_secrets: bool = True) -> dict[str, Any]:
    data = _read_raw()
    if not mask_secrets:
        return data

    out: dict[str, Any] = {}
    for key, cfg in data.items():
        copy = dict(cfg)
        token = str(copy.get("token") or "")
        copy["hasToken"] = bool(token or os.environ.get("GITHUB_TOKEN"))
        copy["token"] = ""
        out[key] = copy
    return out


def save_connectors(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Конфигурация коннекторов должна быть объектом.")
    current = _read_raw()
    gh_in = raw.get("github") if isinstance(raw.get("github"), dict) else {}
    gh_cur = current["github"]

    token = str(gh_in.get("token") or "").strip()
    if not token and gh_in.get("keepToken"):
        token = str(gh_cur.get("token") or "")

    current["github"] = {
        "id": "github",
        "name": "GitHub",
        "enabled": bool(gh_in.get("enabled", gh_cur.get("enabled", False))),
        "token": token,
        "defaultOwner": str(gh_in.get("defaultOwner") or "").strip(),
    }

    path = connectors_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)
    return get_connectors(mask_secrets=True)


def _github_token() -> str:
    cfg = _read_raw()["github"]
    token = str(cfg.get("token") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if token:
        return token
    try:
        out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=2.0)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except Exception:  # noqa: BLE001
        pass
    return ""


def _gh_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "hoshi-desktop",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = _github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _gh_request(method: str, path: str, *, params: dict[str, Any] | None = None, body: dict[str, Any] | None = None) -> Any:
    url = f"https://api.github.com{path}"
    resp = httpx.request(
        method,
        url,
        headers=_gh_headers(),
        params=params,
        json=body,
        timeout=15.0,
    )
    if resp.status_code >= 400:
        try:
            err = resp.json().get("message")
        except Exception:  # noqa: BLE001
            err = resp.text[:300]
        raise RuntimeError(f"GitHub API {resp.status_code}: {err}")
    return resp.json()


def _normalize_repo(repo: str) -> str:
    cleaned = repo.strip()
    if "/" not in cleaned:
        owner = _read_raw()["github"].get("defaultOwner") or ""
        if owner:
            cleaned = f"{owner}/{cleaned}"
    if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", cleaned):
        raise ValueError(f"Укажи репозиторий в формате owner/repo, получено: {repo!r}")
    return cleaned


def test_github() -> dict[str, Any]:
    token = _github_token()
    if not token:
        return {"ok": False, "error": "Не задан GitHub Token (и не найден gh auth token)."}
    try:
        user = _gh_request("GET", "/user")
        return {
            "ok": True,
            "login": user.get("login"),
            "name": user.get("name"),
            "url": user.get("html_url"),
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


def github_enabled() -> bool:
    return bool(_read_raw()["github"].get("enabled"))


GITHUB_TOOLS = [
    {
        "type": "function",
        "name": "github_me",
        "description": "Возвращает профиль авторизованного пользователя GitHub.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "type": "function",
        "name": "github_list_repos",
        "description": "Список репозиториев пользователя или организации на GitHub.",
        "parameters": {
            "type": "object",
            "properties": {
                "owner": {"type": "string", "description": "Имя пользователя/организации (пусто — свои репозитории)."},
                "limit": {"type": "integer", "description": "Сколько репозиториев вернуть (до 30)."},
            },
        },
    },
    {
        "type": "function",
        "name": "github_get_repo",
        "description": "Информация о репозитории GitHub (описание, звёзды, ветка по умолчанию).",
        "parameters": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "Репозиторий owner/repo."}
            },
            "required": ["repo"],
        },
    },
    {
        "type": "function",
        "name": "github_list_issues",
        "description": "Список issues и pull requests в репозитории GitHub.",
        "parameters": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "Репозиторий owner/repo."},
                "state": {"type": "string", "enum": ["open", "closed", "all"]},
                "limit": {"type": "integer"},
            },
            "required": ["repo"],
        },
    },
    {
        "type": "function",
        "name": "github_get_issue",
        "description": "Читает конкретный issue/PR и его комментарии в репозитории GitHub.",
        "parameters": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "Репозиторий owner/repo."},
                "number": {"type": "integer", "description": "Номер issue/PR."},
            },
            "required": ["repo", "number"],
        },
    },
    {
        "type": "function",
        "name": "github_create_issue",
        "description": "Создаёт новый issue в репозитории GitHub.",
        "parameters": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "Репозиторий owner/repo."},
                "title": {"type": "string", "description": "Заголовок issue."},
                "body": {"type": "string", "description": "Текст описания."},
            },
            "required": ["repo", "title"],
        },
    },
    {
        "type": "function",
        "name": "github_read_file",
        "description": "Читает содержимое файла или папки из репозитория GitHub.",
        "parameters": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "Репозиторий owner/repo."},
                "path": {"type": "string", "description": "Путь внутри репозитория (или пусто для корня)."},
                "ref": {"type": "string", "description": "Ветка или commit SHA (необязательно)."},
            },
            "required": ["repo"],
        },
    },
    {
        "type": "function",
        "name": "github_search_code",
        "description": "Ищет код или репозитории на GitHub.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Поисковый запрос (например 'tauri repo:user/app')."}
            },
            "required": ["query"],
        },
    },
]


def execute_github_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "github_me":
        u = _gh_request("GET", "/user")
        return {"ok": True, "login": u.get("login"), "name": u.get("name"), "bio": u.get("bio"), "url": u.get("html_url")}

    if name == "github_list_repos":
        owner = str(args.get("owner") or "").strip()
        limit = max(1, min(int(args.get("limit") or 15), 30))
        if owner:
            items = _gh_request("GET", f"/users/{owner}/repos", params={"sort": "updated", "per_page": limit})
        else:
            items = _gh_request("GET", "/user/repos", params={"sort": "updated", "per_page": limit})
        return {
            "ok": True,
            "repos": [
                {
                    "full_name": r.get("full_name"),
                    "private": r.get("private"),
                    "stars": r.get("stargazers_count"),
                    "language": r.get("language"),
                    "description": r.get("description"),
                    "url": r.get("html_url"),
                }
                for r in items
            ],
        }

    if name == "github_get_repo":
        repo = _normalize_repo(str(args.get("repo") or ""))
        r = _gh_request("GET", f"/repos/{repo}")
        return {
            "ok": True,
            "full_name": r.get("full_name"),
            "description": r.get("description"),
            "default_branch": r.get("default_branch"),
            "stars": r.get("stargazers_count"),
            "forks": r.get("forks_count"),
            "open_issues": r.get("open_issues_count"),
            "url": r.get("html_url"),
        }

    if name == "github_list_issues":
        repo = _normalize_repo(str(args.get("repo") or ""))
        state = str(args.get("state") or "open")
        limit = max(1, min(int(args.get("limit") or 15), 30))
        items = _gh_request("GET", f"/repos/{repo}/issues", params={"state": state, "per_page": limit})
        return {
            "ok": True,
            "issues": [
                {
                    "number": i.get("number"),
                    "title": i.get("title"),
                    "state": i.get("state"),
                    "is_pr": "pull_request" in i,
                    "author": (i.get("user") or {}).get("login"),
                    "url": i.get("html_url"),
                }
                for i in items
            ],
        }

    if name == "github_get_issue":
        repo = _normalize_repo(str(args.get("repo") or ""))
        num = int(args.get("number"))
        issue = _gh_request("GET", f"/repos/{repo}/issues/{num}")
        comments = _gh_request("GET", f"/repos/{repo}/issues/{num}/comments", params={"per_page": 20})
        return {
            "ok": True,
            "number": issue.get("number"),
            "title": issue.get("title"),
            "state": issue.get("state"),
            "body": (issue.get("body") or "")[:4000],
            "comments": [
                {"author": (c.get("user") or {}).get("login"), "body": (c.get("body") or "")[:1000]}
                for c in comments
            ],
        }

    if name == "github_create_issue":
        repo = _normalize_repo(str(args.get("repo") or ""))
        title = str(args.get("title") or "").strip()
        body = str(args.get("body") or "")
        created = _gh_request("POST", f"/repos/{repo}/issues", body={"title": title, "body": body})
        return {"ok": True, "number": created.get("number"), "url": created.get("html_url")}

    if name == "github_read_file":
        import base64

        repo = _normalize_repo(str(args.get("repo") or ""))
        path = str(args.get("path") or "").lstrip("/")
        params = {"ref": str(args["ref"])} if args.get("ref") else None
        data = _gh_request("GET", f"/repos/{repo}/contents/{path}", params=params)
        if isinstance(data, list):
            return {
                "ok": True,
                "type": "dir",
                "entries": [{"name": e.get("name"), "type": e.get("type"), "path": e.get("path")} for e in data],
            }
        raw_b64 = str(data.get("content") or "")
        text = base64.b64decode(raw_b64).decode("utf-8", errors="replace") if raw_b64 else ""
        return {"ok": True, "type": "file", "path": data.get("path"), "content": text[:8000]}

    if name == "github_search_code":
        q = str(args.get("query") or "").strip()
        res = _gh_request("GET", "/search/code", params={"q": q, "per_page": 10})
        return {
            "ok": True,
            "total": res.get("total_count"),
            "items": [
                {
                    "repo": (i.get("repository") or {}).get("full_name"),
                    "path": i.get("path"),
                    "url": i.get("html_url"),
                }
                for i in (res.get("items") or [])
            ],
        }

    return {"ok": False, "error": f"unknown github tool: {name}"}
