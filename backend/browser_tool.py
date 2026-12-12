from __future__ import annotations

from typing import Any, Callable
from urllib.parse import quote_plus

import httpx
from bs4 import BeautifulSoup

MAX_PAGE_TEXT = 5500
MAX_ELEMENTS = 35

_TAURI_BRIDGE: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None


def set_tauri_bridge(bridge: Callable[[str, dict[str, Any]], dict[str, Any]] | None) -> None:
    """Регистрирует мост к встроенному Tauri WebView-браузеру."""
    global _TAURI_BRIDGE
    _TAURI_BRIDGE = bridge


def _call_tauri(op: str, args: dict[str, Any] | None = None) -> dict[str, Any] | None:
    if _TAURI_BRIDGE is None:
        return None
    return _TAURI_BRIDGE(op, args or {})


def _http_fallback_open(url: str) -> dict[str, Any]:
    target = url.strip()
    if not target.startswith(("http://", "https://")):
        target = "https://" + target
    resp = httpx.get(
        target,
        follow_redirects=True,
        timeout=12.0,
        headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Safari/537.36"},
    )
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    title = soup.title.get_text(strip=True) if soup.title else ""
    text = "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())
    elements = [
        {
            "idx": idx,
            "tag": "a",
            "label": a.get_text(" ", strip=True)[:70],
            "href": str(a.get("href") or "")[:120],
        }
        for idx, a in enumerate(soup.select("a[href]")[:MAX_ELEMENTS])
    ]
    return {
        "ok": True,
        "engine": "httpx-fallback",
        "url": str(resp.url),
        "title": title,
        "text": text[:MAX_PAGE_TEXT],
        "elements": elements,
    }


def browser_open(url: str, visible: bool | None = None) -> dict[str, Any]:
    """Открывает URL во встроенном личном браузере Hoshi (Tauri WebView)."""
    args: dict[str, Any] = {"url": url}
    if visible is not None:
        args["visible"] = visible
    res = _call_tauri("open", args)
    if res is not None:
        return res
    return _http_fallback_open(url)


def browser_takeover(url: str | None = None, visible: bool = True) -> dict[str, Any]:
    """Показывает или скрывает окно встроенного Tauri-браузера, чтобы пользователь мог взять управление."""
    args: dict[str, Any] = {"visible": visible}
    if url:
        args["url"] = url
    res = _call_tauri("takeover", args)
    if res is not None:
        return res
    return {"ok": False, "error": "Встроенный Tauri-браузер доступен только внутри десктопного приложения."}


def browser_read() -> dict[str, Any]:
    """Читает текущую страницу встроенного браузера Hoshi."""
    res = _call_tauri("read")
    if res is not None:
        return res
    return {"ok": False, "error": "Встроенный Tauri-браузер недоступен в автономном CLI-режиме."}


def browser_click(target: str) -> dict[str, Any]:
    """Кликает по элементу на странице (#index, CSS-селектор или текст)."""
    res = _call_tauri("click", {"target": target})
    if res is not None:
        return res
    return {"ok": False, "error": "Встроенный Tauri-браузер недоступен в автономном CLI-режиме."}


def browser_type(target: str, text: str, submit: bool = False) -> dict[str, Any]:
    """Вводит текст в поле на странице встроенного браузера."""
    res = _call_tauri("type", {"target": target, "text": text, "submit": submit})
    if res is not None:
        return res
    return {"ok": False, "error": "Встроенный Tauri-браузер недоступен в автономном CLI-режиме."}


def browser_scroll(direction: str = "down") -> dict[str, Any]:
    """Прокручивает страницу встроенного браузера."""
    res = _call_tauri("scroll", {"direction": direction})
    if res is not None:
        return res
    return {"ok": False, "error": "Встроенный Tauri-браузер недоступен в автономном CLI-режиме."}


def browser_back() -> dict[str, Any]:
    """Возвращается назад в истории встроенного браузера."""
    res = _call_tauri("back")
    if res is not None:
        return res
    return {"ok": False, "error": "Встроенный Tauri-браузер недоступен в автономном CLI-режиме."}


def browser_search(query: str, max_results: int = 8) -> dict[str, Any]:
    """Ищет информацию в интернете (DuckDuckGo HTML/Lite + встроенный браузер fallback)."""
    q = query.strip()
    if not q:
        return {"ok": False, "error": "Пустой поисковый запрос."}

    limit = max(1, min(int(max_results or 8), 15))
    headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Safari/537.36"}

    try:
        resp = httpx.get(
            f"https://html.duckduckgo.com/html/?q={quote_plus(q)}",
            follow_redirects=True,
            timeout=10.0,
            headers=headers,
        )
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        results = []
        for item in soup.select(".result")[:limit]:
            title_el = item.select_one(".result__a")
            snippet_el = item.select_one(".result__snippet")
            if not title_el:
                continue
            results.append(
                {
                    "title": title_el.get_text(" ", strip=True),
                    "url": str(title_el.get("href") or ""),
                    "snippet": snippet_el.get_text(" ", strip=True) if snippet_el else "",
                }
            )
        if results:
            return {"ok": True, "query": q, "results": results}
    except Exception:  # noqa: BLE001
        pass

    try:
        resp = httpx.post(
            "https://lite.duckduckgo.com/lite/",
            data={"q": q},
            follow_redirects=True,
            timeout=10.0,
            headers=headers,
        )
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        results = [
            {"title": a.get_text(" ", strip=True), "url": str(a.get("href") or ""), "snippet": ""}
            for a in soup.select("a.result-link")[:limit]
        ]
        if results:
            return {"ok": True, "query": q, "results": results}
    except Exception:  # noqa: BLE001
        pass

    return browser_open(f"https://duckduckgo.com/?q={quote_plus(q)}")


def browser_status() -> dict[str, Any]:
    res = _call_tauri("status")
    if res is not None:
        return res
    return {"ok": True, "running": False, "visible": False, "url": None, "engine": "tauri-webview"}


def browser_close() -> dict[str, Any]:
    res = _call_tauri("close")
    if res is not None:
        return res
    return {"ok": True, "running": False, "visible": False, "engine": "tauri-webview"}
