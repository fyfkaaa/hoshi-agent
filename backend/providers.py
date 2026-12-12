from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx
from config_paths import config_file

DEFAULT_GEMINI_MODELS_META: list[dict[str, Any]] = [
    {
        "id": "gemini-4-hydrogen",
        "name": "Gemini 4 Hydrogen",
        "thinking": True,
        "effortLevels": ["low", "medium", "high", "xhigh"],
        "defaultEffort": "high",
    },
    {
        "id": "gemini-4-neon",
        "name": "Gemini 4 Neon",
        "thinking": True,
        "effortLevels": ["low", "medium", "high", "xhigh"],
        "defaultEffort": "high",
    },
    {
        "id": "gemini-4-carbon",
        "name": "Gemini 4 Carbon",
        "thinking": True,
        "effortLevels": ["low", "medium", "high"],
        "defaultEffort": "medium",
    },
    {
        "id": "gemini-3.5-flash-lite",
        "name": "Gemini 3.5 Flash-Lite",
        "thinking": True,
        "effortLevels": ["minimal", "low", "medium", "high"],
        "defaultEffort": "minimal",
    },
]

BUILTIN_GEMINI_PROVIDER: dict[str, Any] = {
    "id": "gemini",
    "name": "Google Gemini",
    "kind": "gemini",
    "baseUrl": "",
    "apiKey": "",
    "models": [m["id"] for m in DEFAULT_GEMINI_MODELS_META],
    "modelsMeta": list(DEFAULT_GEMINI_MODELS_META),
    "builtin": True,
}

_EXCLUDED_GEMINI_FRAGMENTS = (
    "-tts",
    "-image",
    "transcribe",
    "-live",
    "embedding",
    "imagen",
    "veo",
    "lyria",
    "genie",
    "omni",
    "decision",
    "robotics",
    "computer-use",
    "aqa",
    "gemini-1.",
    "gemini-2.",
    "gemini-4-argon",
    "gemini-pro-latest",
    "gemini-flash-latest",
    "gemini-flash-lite-latest",
    "nano-banana",
)


def providers_file_path() -> Path:
    return config_file("providers.json", "providers.json")


def infer_model_capabilities(
    provider_kind: str,
    model_id: str,
    api_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Определяет поддерживаемые уровни effort и thinking по модели и метаданным API."""
    low_id = model_id.strip().lower()
    meta = api_meta or {}
    display_name = str(meta.get("display_name") or meta.get("name") or model_id).strip()

    if provider_kind == "gemini":
        for preset in DEFAULT_GEMINI_MODELS_META:
            if preset["id"] == model_id:
                return dict(preset)

        thinking = meta.get("thinking")
        if thinking is False:
            return {
                "id": model_id,
                "name": display_name,
                "thinking": False,
                "effortLevels": [],
                "defaultEffort": None,
            }

        if any(tag in low_id for tag in ("gemini-4-hydrogen", "gemini-4-neon")):
            levels = ["low", "medium", "high", "xhigh"]
            default = "high"
        elif any(tag in low_id for tag in ("gemini-4-", "gemini-3.8-flash", "gemini-3.1-pro")):
            levels = ["low", "medium", "high"]
            default = "high" if "pro" in low_id else "medium"
        elif "gemini-3-pro" in low_id:
            levels = ["low", "high"]
            default = "high"
        elif any(tag in low_id for tag in ("flash-lite", "3.6-flash", "3-flash")):
            levels = ["minimal", "low", "medium", "high"]
            default = "minimal" if "lite" in low_id else "medium"
        elif "gemma-4" in low_id:
            levels = ["low", "medium", "high"]
            default = "medium"
        elif thinking is True or "gemini-" in low_id:
            levels = ["low", "medium", "high"]
            default = "medium"
        else:
            levels = []
            default = None

        return {
            "id": model_id,
            "name": display_name,
            "thinking": bool(levels) or bool(thinking),
            "effortLevels": levels,
            "defaultEffort": default,
        }

    # OpenAI-compatible провайдеры (поддержка OpenRouter, LiteLLM, custom-прокси с supports_reasoning и т.п.)
    supported_params = [str(p).lower() for p in (meta.get("supported_parameters") or [])]
    has_reasoning_param = "reasoning" in supported_params or "reasoning_effort" in supported_params
    supports_reasoning_flag = meta.get("supports_reasoning")
    if supports_reasoning_flag is None:
        supports_reasoning_flag = meta.get("reasoning")
    if supports_reasoning_flag is None:
        supports_reasoning_flag = meta.get("thinking")

    explicit_non_reasoning = (
        supports_reasoning_flag is False
        or (bool(meta.get("_from_api")) and not has_reasoning_param and not supports_reasoning_flag)
    )

    if explicit_non_reasoning:
        return {
            "id": model_id,
            "name": display_name,
            "thinking": False,
            "effortLevels": [],
            "defaultEffort": None,
        }

    if any(tok in low_id for tok in ("gpt-5", "gpt-6", "codex")):
        levels = ["minimal", "low", "medium", "high", "xhigh"]
        default = "medium"
    elif any(
        tok in low_id
        for tok in (
            "gemini-4-hydrogen",
            "gemini-4-neon",
            "hy4",
            "claude-opus-4-6",
            "claude-opus-4-7",
            "claude-opus-4-8",
            "claude-opus-5",
            "claude-sonnet-5",
            "claude-fable-5",
        )
    ):
        levels = ["low", "medium", "high", "xhigh"]
        default = "high"
    elif any(tok in low_id for tok in ("flash-lite", "3.6-flash", "3-flash")):
        levels = ["minimal", "low", "medium", "high"]
        default = "medium"
    elif (
        has_reasoning_param
        or supports_reasoning_flag is True
        or any(
            tok in low_id
            for tok in (
                "o1",
                "o3",
                "o4",
                "claude",
                "gemini",
                "deepseek",
                "qwen",
                "qwq",
                "glm",
                "kimi",
                "minimax",
                "grok",
                "nemotron",
                "mimo",
                "step-",
                "muse",
                "thinking",
                "-r1",
            )
        )
    ):
        levels = ["low", "medium", "high"]
        default = "medium"
    else:
        # Для вручную добавленной неизвестной модели даём стандартный диапазон
        levels = ["low", "medium", "high"]
        default = "medium"

    return {
        "id": model_id,
        "name": display_name,
        "thinking": True,
        "effortLevels": levels,
        "defaultEffort": default,
    }


CURRENT_META_VERSION = 2


def model_input_limit(meta: dict[str, Any]) -> int | None:
    for key in ("inputTokenLimit", "input_token_limit", "context_length", "context_window"):
        value = meta.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value
    return None


def _normalize_models_and_meta(
    kind: str,
    raw_models: Any,
    raw_meta: Any,
    meta_version: int = CURRENT_META_VERSION,
) -> tuple[list[str], list[dict[str, Any]]]:
    meta_by_id: dict[str, dict[str, Any]] = {}
    if isinstance(raw_meta, list) and meta_version >= CURRENT_META_VERSION:
        for item in raw_meta:
            if isinstance(item, dict) and item.get("id"):
                mid = str(item["id"]).strip()
                inferred = infer_model_capabilities(kind, mid, item)
                if isinstance(item.get("effortLevels"), list):
                    inferred["effortLevels"] = [str(x).lower() for x in item["effortLevels"] if str(x).strip()]
                if item.get("defaultEffort"):
                    inferred["defaultEffort"] = str(item["defaultEffort"]).lower()
                if "thinking" in item:
                    inferred["thinking"] = bool(item["thinking"])
                if limit := model_input_limit(item):
                    inferred["inputTokenLimit"] = limit
                meta_by_id[mid] = inferred

    seen: set[str] = set()
    models: list[str] = []
    if isinstance(raw_models, list):
        for item in raw_models:
            name = str(item or "").strip()
            if name and name not in seen:
                seen.add(name)
                models.append(name)

    models_meta = [meta_by_id.get(m) or infer_model_capabilities(kind, m) for m in models]
    return models, models_meta


def _normalize_provider(raw: dict[str, Any]) -> dict[str, Any]:
    pid = str(raw.get("id") or "").strip() or "custom"
    kind = str(raw.get("kind") or "openai").strip().lower()
    if kind not in {"gemini", "openai"}:
        kind = "openai"

    meta_ver = int(raw.get("metaVersion") or 1)
    models, models_meta = _normalize_models_and_meta(
        kind, raw.get("models"), raw.get("modelsMeta"), meta_version=meta_ver
    )
    if pid == "gemini" and not models:
        models = [m["id"] for m in DEFAULT_GEMINI_MODELS_META]
        models_meta = list(DEFAULT_GEMINI_MODELS_META)

    return {
        "id": pid,
        "name": str(raw.get("name") or pid).strip(),
        "kind": kind,
        "baseUrl": str(raw.get("baseUrl") or "").strip().rstrip("/"),
        "apiKey": str(raw.get("apiKey") or "").strip(),
        "models": models,
        "modelsMeta": models_meta,
        "metaVersion": CURRENT_META_VERSION,
        "builtin": bool(raw.get("builtin", pid == "gemini")),
    }


def list_providers(mask_keys: bool = False) -> list[dict[str, Any]]:
    """Возвращает список провайдеров (всегда включает встроенный Google Gemini)."""
    path = providers_file_path()
    loaded: list[dict[str, Any]] = []
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                loaded = [_normalize_provider(item) for item in raw if isinstance(item, dict)]
        except (OSError, json.JSONDecodeError):
            loaded = []

    by_id = {p["id"]: p for p in loaded}
    if "gemini" not in by_id:
        loaded.insert(0, dict(BUILTIN_GEMINI_PROVIDER))

    if not mask_keys:
        return loaded

    masked: list[dict[str, Any]] = []
    for p in loaded:
        copy = dict(p)
        key = copy.get("apiKey") or ""
        copy["hasApiKey"] = bool(key)
        copy["apiKey"] = ""
        masked.append(copy)
    return masked


def save_providers(raw_list: Any) -> list[dict[str, Any]]:
    """Сохраняет провайдеров; keepApiKey=True сохраняет существующий секрет."""
    if not isinstance(raw_list, list):
        raise ValueError("Список провайдеров должен быть массивом.")

    existing = {p["id"]: p for p in list_providers(mask_keys=False)}
    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for item in raw_list:
        if not isinstance(item, dict):
            continue
        p = _normalize_provider(item)
        if p["id"] in seen_ids:
            continue
        seen_ids.add(p["id"])

        if item.get("keepApiKey") and not p["apiKey"] and p["id"] in existing:
            p["apiKey"] = existing[p["id"]].get("apiKey", "")

        normalized.append(p)

    if "gemini" not in seen_ids:
        normalized.insert(0, dict(BUILTIN_GEMINI_PROVIDER))

    path = providers_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)
    return list_providers(mask_keys=True)


def resolve_provider(provider_id: str | None, model_name: str | None) -> tuple[dict[str, Any], str]:
    """Находит провайдер и модель по ID (с фолбэком на Google Gemini)."""
    providers = list_providers(mask_keys=False)
    by_id = {p["id"]: p for p in providers}

    provider = by_id.get((provider_id or "").strip())
    if provider is None and model_name:
        for candidate in providers:
            if model_name in candidate.get("models", []):
                provider = candidate
                break

    if provider is None:
        provider = by_id["gemini"]

    model = (model_name or "").strip()
    if not model:
        models = provider.get("models") or []
        model = models[0] if models else DEFAULT_GEMINI_MODELS_META[0]["id"]

    return provider, model


def get_model_meta(provider: dict[str, Any], model_id: str) -> dict[str, Any]:
    for item in provider.get("modelsMeta") or []:
        if item.get("id") == model_id:
            return item
    return infer_model_capabilities(provider.get("kind", "gemini"), model_id)


def fetch_provider_models(
    *,
    provider_id: str | None = None,
    kind: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Автопарсит доступные модели у Gemini или OpenAI-compatible провайдера."""
    existing = None
    if provider_id:
        for p in list_providers(mask_keys=False):
            if p["id"] == provider_id:
                existing = p
                break

    eff_kind = (kind or (existing or {}).get("kind") or "openai").strip().lower()
    eff_url = (base_url if base_url is not None else (existing or {}).get("baseUrl") or "").strip().rstrip("/")
    eff_key = (api_key or (existing or {}).get("apiKey") or "").strip()

    if eff_kind == "gemini":
        from google import genai

        resolved_key = eff_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not resolved_key:
            return {"ok": False, "error": "Не задан GEMINI_API_KEY для автопарсинга моделей."}

        client = (
            genai.Client(api_key=resolved_key, http_options={"base_url": eff_url})
            if eff_url
            else genai.Client(api_key=resolved_key)
        )
        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        for m in client.models.list():
            mid = str(getattr(m, "name", "")).replace("models/", "").strip()
            if not mid or mid in seen:
                continue
            low = mid.lower()
            if any(frag in low for frag in _EXCLUDED_GEMINI_FRAGMENTS):
                continue
            actions = [str(a) for a in (getattr(m, "supported_actions", None) or [])]
            if actions and "generateContent" not in actions:
                continue
            seen.add(mid)
            items.append(
                infer_model_capabilities(
                    "gemini",
                    mid,
                    {
                        "name": getattr(m, "display_name", None) or mid,
                        "thinking": getattr(m, "thinking", None),
                    },
                )
            )
            if limit := getattr(m, "input_token_limit", None):
                items[-1]["inputTokenLimit"] = limit

        # Ставим приоритетные Gemini 4 модели первыми
        priority = {m["id"]: idx for idx, m in enumerate(DEFAULT_GEMINI_MODELS_META)}
        items.sort(key=lambda x: (priority.get(x["id"], 999), x["id"]))
        models = [x["id"] for x in items]
    else:
        if not eff_url:
            return {"ok": False, "error": "Укажи Base URL для автопарсинга моделей."}

        headers = {"Accept": "application/json"}
        if eff_key:
            headers["Authorization"] = f"Bearer {eff_key}"

        url = eff_url if eff_url.endswith("/models") else f"{eff_url}/models"
        resp = httpx.get(url, headers=headers, timeout=15.0, follow_redirects=True)
        resp.raise_for_status()
        payload = resp.json()
        raw_list = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(raw_list, list):
            return {"ok": False, "error": "Неожиданный формат ответа /models."}

        items = []
        seen = set()
        for entry in raw_list:
            if not isinstance(entry, dict):
                continue
            mid = str(entry.get("id") or "").strip()
            if not mid or mid in seen:
                continue
            seen.add(mid)
            entry_with_flag = dict(entry)
            entry_with_flag["_from_api"] = True
            items.append(infer_model_capabilities("openai", mid, entry_with_flag))
            if limit := model_input_limit(entry):
                items[-1]["inputTokenLimit"] = limit
        items.sort(key=lambda x: x["id"])
        models = [x["id"] for x in items]

    if existing:
        all_providers = list_providers(mask_keys=False)
        for p in all_providers:
            if p["id"] == existing["id"]:
                p["models"] = models
                p["modelsMeta"] = items
                p["metaVersion"] = CURRENT_META_VERSION
        save_providers(all_providers)
        return {
            "ok": True,
            "models": models,
            "modelsMeta": items,
            "providers": list_providers(mask_keys=True),
        }

    return {"ok": True, "models": models, "modelsMeta": items}
