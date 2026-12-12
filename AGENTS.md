# AGENTS.md

Руководство для AI-агентов, работающих с репозиторием **Hoshi-VibeCodeTest**.

## О проекте

**Hoshi** — десктопный AI-ассистент на базе **Tauri v2** с локальным веб-интерфейсом и внешними обработчиками на **Python** / **Lua**, а также отдельными прототипами CLI-агентов для Telegram.

## Структура репозитория

- `src/` — фронтенд (Vite root в `vite.config.js`):
  - `index.html` — разметка интерфейса (сайдбар с чатами/проектами, рабочая область, композер с выбором режима/модели/reasoning effort, модалка настроек).
  - `main.js` — чистый Vanilla JS (без фреймворков), управление состоянием через `localStorage` (`hoshi_ui_state_v2`), вызов Tauri-команд через `window.__TAURI__?.core?.invoke`.
  - `styles.css` — Tailwind CSS v4 (`@import "tailwindcss";`) и базовые стили тёмной монохромной темы.
- `src-tauri/` — Rust-бэкенд на Tauri v2 (`edition = "2024"`, lib `Hoshi_VibeCodeTest_lib`):
  - `src/lib.rs` — команды `call_python` и `call_lua`, запускающие скрипты из `backend/` через `tauri::async_runtime::spawn_blocking`.
  - `src/main.rs` — точка входа бинарника.
  - `tauri.conf.json` — конфиг Tauri (`withGlobalTauri: true`, devUrl `http://localhost:1420`, `frontendDist: "../dist"`).
  - `capabilities/default.json` — права (`core:default`, `opener:default`).
- `backend/` — внешние скрипты-обработчики для Tauri:
  - `app.py` — Python-обработчик (`python3 backend/app.py <action> <payload>`).
  - `app.lua` — Lua-обработчик (`lua backend/app.lua <action> <payload>`).
  - Оба пока реализуют только `action == "ping"` и возвращают JSON в `stdout`.
- `selfcode-backendtest/` — экспериментальные Python CLI-агенты (`openai-agents` + `AsyncOpenAI`):
  - `tgHelper.py` — Telegram-агент на Telethon с набором инструментов `@tgtool` (`TG_TOOLS`), стриминговым REPL и загрузкой `.env`.
  - `main1.py` — минимальный демо-скрипт с `run_demo_loop` и инструментом `neofetch`.
  - `hoshi_telethon.session` — локальный файл сессии Telethon.
- `dist/`, `node_modules/`, `src-tauri/target/` — артефакты сборки и зависимости (не редактировать вручную).

## Команды разработки и сборки

- Фронтенд (Vite dev-сервер на порту `1420`, `strictPort: true`):
  ```bash
  npm run dev
  ```
- Сборка фронтенда в `dist/`:
  ```bash
  npm run build
  ```
- Запуск десктопного приложения в dev-режиме:
  ```bash
  npm run tauri dev
  ```
- Релизная сборка Tauri:
  ```bash
  npm run tauri build
  ```
- Проверка Rust-части без полной сборки:
  ```bash
  cargo check --manifest-path src-tauri/Cargo.toml
  ```
- Запуск Telegram CLI-прототипа (требуются переменные `TG_API_ID`, `TG_API_HASH`, `OPENAI_API_KEY` в `selfcode-backendtest/.env` или окружении):
  ```bash
  python3 selfcode-backendtest/tgHelper.py
  ```

## Правила и соглашения для изменений

### Фронтенд (`src/`)
- Стилизация только через **Tailwind CSS v4** (классы в разметке/JS и `src/styles.css`). Не подключать сторонние UI-фреймворки без явного запроса.
- Сохранять тёмную монохромную палитру (`#0e0e0e`, `#161616`, `#1a1a1a`, `#242424`, `#f2f2f2`) и русский язык интерфейса.
- Пока `withGlobalTauri: true` включён, вызовы к Rust идут через `window.__TAURI__?.core?.invoke` (с фолбэком в браузере без Tauri, как сейчас в `handleSend`).

### Мост Tauri ↔ Backend (`src-tauri/` и `backend/`)
- Контракт запуска скриптов: `call_python` / `call_lua` передают ровно два позиционных аргумента — `action` и `payload` (JSON-строку), ожидают результат в `stdout` (код возврата `0`) или сообщение об ошибке в `stderr`.
- Для лёгких локальных скриптов предпочитать **Lua** (`backend/app.lua`), для работы с SDK/сетью/AI — **Python** (`backend/app.py`), для нативных системных задач и высокой скорости — **Rust** (`src-tauri/src/`).
- Учитывать, что `backend_path` в `src-tauri/src/lib.rs` в dev-режиме ищет `../backend/<file>`, а в release падает на относительный `backend/<file>` — при подготовке релизного бандла нужно настроить `bundle.resources` в `tauri.conf.json` или перенести логику в Rust/sidecar.

### Безопасность и гигиена репозитория
- **Никогда не коммитить** и не выводить в логи `.env`, API-ключи и файлы сессий (`*.session`, включая `selfcode-backendtest/hoshi_telethon.session`).
- Не хардкодить секреты в коде (в `selfcode-backendtest/main1.py` остался тестовый ключ — ориентироваться на `os.environ` как в `tgHelper.py`).
- При добавлении новых `.session` или `.env` файлов следить, чтобы они были покрыты `.gitignore`.
