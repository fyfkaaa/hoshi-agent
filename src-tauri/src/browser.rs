use serde_json::{json, Value};
use std::{
    path::PathBuf,
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc, Arc, Condvar, Mutex,
    },
    time::{Duration, Instant},
};
use tauri::{
    webview::PageLoadEvent, AppHandle, Emitter, Manager, Url, WebviewUrl, WebviewWindow,
    WebviewWindowBuilder, WindowEvent,
};

pub const BROWSER_LABEL: &str = "hoshi-browser";
const MAX_PAGE_TEXT: usize = 5500;
const MAX_ELEMENTS: usize = 35;

#[derive(Default)]
struct LoadSync {
    seq: u64,
    loading: bool,
    loaded_once: bool,
}

#[derive(Clone)]
pub struct BrowserState {
    visible: Arc<Mutex<bool>>,
    last_url: Arc<Mutex<String>>,
    last_title: Arc<Mutex<String>>,
    destroying: Arc<AtomicBool>,
    load_sync: Arc<(Mutex<LoadSync>, Condvar)>,
}

impl Default for BrowserState {
    fn default() -> Self {
        Self {
            visible: Arc::new(Mutex::new(false)),
            last_url: Arc::new(Mutex::new("about:blank".to_string())),
            last_title: Arc::new(Mutex::new(String::new())),
            destroying: Arc::new(AtomicBool::new(false)),
            load_sync: Arc::new((Mutex::new(LoadSync::default()), Condvar::new())),
        }
    }
}

fn data_dir() -> PathBuf {
    let path = data_root().join("browser");
    if !path.exists() {
        let legacy = legacy_browser_dir();
        if legacy.is_dir() {
            let _ = copy_directory(&legacy, &path);
        }
    }
    path
}

fn data_root() -> PathBuf {
    if let Ok(path) = std::env::var("HOSHI_DATA_DIR") {
        if !path.trim().is_empty() {
            return PathBuf::from(path);
        }
    }
    #[cfg(target_os = "windows")]
    if let Some(root) = std::env::var_os("LOCALAPPDATA").or_else(|| std::env::var_os("APPDATA")) {
        return PathBuf::from(root).join("hoshi-agent");
    }
    #[cfg(target_os = "macos")]
    if let Ok(home) = std::env::var("HOME") {
        return PathBuf::from(home).join("Library").join("Application Support").join("hoshi-agent");
    }
    if let Ok(xdg) = std::env::var("XDG_DATA_HOME") {
        if !xdg.trim().is_empty() {
            return PathBuf::from(xdg.trim()).join("hoshi-agent");
        }
    }
    if let Ok(home) = std::env::var("HOME") {
        return PathBuf::from(home).join(".local").join("share").join("hoshi-agent");
    }
    PathBuf::from(".hoshi-agent")
}

fn legacy_browser_dir() -> PathBuf {
    if let Ok(xdg) = std::env::var("XDG_DATA_HOME") {
        if !xdg.trim().is_empty() {
            return PathBuf::from(xdg.trim()).join("hoshi").join("tauri_browser");
        }
    }
    std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."))
        .join(".local")
        .join("share")
        .join("hoshi")
        .join("tauri_browser")
}

fn copy_directory(source: &std::path::Path, target: &std::path::Path) -> std::io::Result<()> {
    std::fs::create_dir_all(target)?;
    for entry in std::fs::read_dir(source)? {
        let entry = entry?;
        let target_path = target.join(entry.file_name());
        if entry.file_type()?.is_dir() {
            copy_directory(&entry.path(), &target_path)?;
        } else {
            std::fs::copy(entry.path(), target_path)?;
        }
    }
    Ok(())
}

fn normalize_url(raw: &str) -> Result<Url, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Err("Пустой URL.".to_string());
    }
    let with_scheme = if trimmed.contains("://") || trimmed == "about:blank" {
        trimmed.to_string()
    } else {
        format!("https://{trimmed}")
    };
    let url = Url::parse(&with_scheme).map_err(|e| format!("Некорректный адрес: {e}"))?;
    if !is_browser_url(&url) {
        return Err("Поддерживаются только адреса HTTP и HTTPS.".into());
    }
    Ok(url)
}

fn is_browser_url(url: &Url) -> bool {
    matches!(url.scheme(), "http" | "https") || url.as_str() == "about:blank"
}

fn emit_status_event(app: &AppHandle, state: &BrowserState) {
    let payload = status_json(app, state);
    let _ = app.emit("hoshi://browser", payload);
}

pub fn force_close_on_app_exit(app: &AppHandle, state: &BrowserState) {
    state.destroying.store(true, Ordering::Relaxed);
    if let Some(win) = app.get_webview_window(BROWSER_LABEL) {
        let _ = win.destroy();
    }
}

fn on_main_thread_sync<T: Send + 'static>(
    app: &AppHandle,
    f: impl FnOnce(AppHandle) -> Result<T, String> + Send + 'static,
) -> Result<T, String> {
    let (tx, rx) = mpsc::channel();
    let app_clone = app.clone();
    app.run_on_main_thread(move || {
        let res = f(app_clone);
        let _ = tx.send(res);
    })
    .map_err(|e| format!("run_on_main_thread error: {e}"))?;

    rx.recv_timeout(Duration::from_secs(10))
        .map_err(|e| format!("Таймаут выполнения в UI-потоке: {e}"))?
}

fn ensure_window(
    app: &AppHandle,
    state: &BrowserState,
    visible_override: Option<bool>,
    initial_url: Option<&str>,
) -> Result<(WebviewWindow, bool), String> {
    if let Some(win) = app.get_webview_window(BROWSER_LABEL) {
        if let Some(vis) = visible_override {
            let st = state.clone();
            let app_c = app.clone();
            on_main_thread_sync(app, move |_| {
                if vis {
                    let _ = win.show();
                    let _ = win.unminimize();
                    let _ = win.set_focus();
                } else {
                    let _ = win.hide();
                }
                if let Ok(mut guard) = st.visible.lock() {
                    *guard = vis;
                }
                emit_status_event(&app_c, &st);
                Ok(())
            })?;
            let refreshed = app
                .get_webview_window(BROWSER_LABEL)
                .ok_or_else(|| "Окно браузера было закрыто".to_string())?;
            return Ok((refreshed, false));
        }
        return Ok((win, false));
    }

    let target_str = initial_url
        .map(|s| s.to_string())
        .or_else(|| state.last_url.lock().ok().map(|u| u.clone()))
        .unwrap_or_else(|| "about:blank".to_string());
    let target_url = normalize_url(&target_str)?;
    let visible = visible_override.unwrap_or(false);
    let st = state.clone();

    if let Ok(mut guard) = st.visible.lock() {
        *guard = visible;
    }
    if let Ok(mut guard) = st.last_url.lock() {
        *guard = target_url.to_string();
    }
    st.destroying.store(false, Ordering::Relaxed);

    let profile = data_dir();
    let _ = std::fs::create_dir_all(&profile);
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = std::fs::set_permissions(&profile, std::fs::Permissions::from_mode(0o700));
    }

    let win = on_main_thread_sync(app, move |app_handle| {
        let sync_for_load = Arc::clone(&st.load_sync);
        let url_for_load = Arc::clone(&st.last_url);
        let app_for_load = app_handle.clone();
        let st_for_load = st.clone();

        let title_for_cb = Arc::clone(&st.last_title);
        let st_for_close = st.clone();
        let app_for_close = app_handle.clone();

        let builder = WebviewWindowBuilder::new(
            &app_handle,
            BROWSER_LABEL,
            WebviewUrl::External(target_url),
        )
        .title("hoshi browser")
        .inner_size(1160.0, 760.0)
        .visible(visible)
        .data_directory(profile)
        .on_navigation(is_browser_url)
        .on_document_title_changed(move |win, title| {
            if let Ok(mut guard) = title_for_cb.lock() {
                *guard = title.clone();
            }
            let _ = win.set_title(&if title.is_empty() {
                "hoshi browser".to_string()
            } else {
                format!("hoshi browser — {title}")
            });
        })
        .on_page_load(move |_win, payload| {
            if let Ok(mut u) = url_for_load.lock() {
                *u = payload.url().to_string();
            }
            let (lock, cvar) = &*sync_for_load;
            if let Ok(mut guard) = lock.lock() {
                match payload.event() {
                    PageLoadEvent::Started => {
                        guard.loading = true;
                    }
                    PageLoadEvent::Finished => {
                        guard.loading = false;
                        guard.loaded_once = true;
                        guard.seq = guard.seq.saturating_add(1);
                        cvar.notify_all();
                    }
                }
            }
            emit_status_event(&app_for_load, &st_for_load);
        });

        let built = builder
            .build()
            .map_err(|e| format!("Не удалось создать окно браузера Tauri: {e}"))?;

        let win_for_close = built.clone();
        built.on_window_event(move |event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                if !st_for_close.destroying.load(Ordering::Relaxed) {
                    api.prevent_close();
                    let _ = win_for_close.hide();
                    if let Ok(mut v) = st_for_close.visible.lock() {
                        *v = false;
                    }
                    emit_status_event(&app_for_close, &st_for_close);
                }
            }
        });

        emit_status_event(&app_handle, &st);
        Ok(built)
    })?;

    Ok((win, true))
}

fn wait_for_load(state: &BrowserState, prev_seq: u64, timeout: Duration) {
    let (lock, cvar) = &*state.load_sync;
    let deadline = Instant::now() + timeout;
    if let Ok(mut guard) = lock.lock() {
        while !(guard.seq > prev_seq && !guard.loading) {
            let now = Instant::now();
            if now >= deadline {
                break;
            }
            let rem = deadline - now;
            let (next, res) = cvar.wait_timeout(guard, rem).unwrap();
            guard = next;
            if res.timed_out() {
                break;
            }
        }
    }
    std::thread::sleep(Duration::from_millis(350));
}

fn wait_until_ready_once(state: &BrowserState, timeout: Duration) {
    let (lock, cvar) = &*state.load_sync;
    let deadline = Instant::now() + timeout;
    if let Ok(mut guard) = lock.lock() {
        while !guard.loaded_once {
            let now = Instant::now();
            if now >= deadline {
                break;
            }
            let (next, res) = cvar.wait_timeout(guard, deadline - now).unwrap();
            guard = next;
            if res.timed_out() {
                break;
            }
        }
    }
}

fn eval_json(app: &AppHandle, win: &WebviewWindow, js: &str) -> Result<Value, String> {
    let (tx, rx) = mpsc::channel();
    let win_c = win.clone();
    let script = js.to_string();

    app.run_on_main_thread(move || {
        let tx_inner = tx.clone();
        if let Err(err) = win_c.eval_with_callback(script, move |raw| {
            let _ = tx_inner.send(Ok(raw));
        }) {
            let _ = tx.send(Err(format!("eval_with_callback error: {err}")));
        }
    })
    .map_err(|e| format!("run_on_main_thread eval error: {e}"))?;

    let raw = rx
        .recv_timeout(Duration::from_secs(12))
        .map_err(|e| format!("Таймаут чтения DOM из WebView: {e}"))??;

    if raw.trim().is_empty() {
        return Ok(json!({}));
    }

    let parsed: Value = serde_json::from_str(&raw).unwrap_or(Value::String(raw.clone()));
    if let Value::String(inner) = &parsed {
        if let Ok(inner_json) = serde_json::from_str::<Value>(inner) {
            return Ok(inner_json);
        }
    }
    Ok(parsed)
}

fn read_page_js() -> String {
    format!(
        r#"(() => {{
  const isVisible = (el) => {{
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }};

  document.querySelectorAll('[data-hoshi-idx]').forEach((el) => el.removeAttribute('data-hoshi-idx'));

  const interactive = [];
  const candidates = document.querySelectorAll('a[href], button, input, textarea, select, [role="button"]');
  let idx = 0;
  for (const el of candidates) {{
    if (idx >= {MAX_ELEMENTS}) break;
    if (!isVisible(el)) continue;
    el.setAttribute('data-hoshi-idx', String(idx));
    const tag = el.tagName.toLowerCase();
    const label = (
      el.innerText ||
      el.getAttribute('aria-label') ||
      el.getAttribute('placeholder') ||
      el.getAttribute('name') ||
      ''
    ).replace(/\s+/g, ' ').trim().slice(0, 70);
    const href = tag === 'a' ? (el.getAttribute('href') || '').slice(0, 120) : '';
    const type = tag === 'input' ? (el.getAttribute('type') || 'text') : '';
    interactive.push({{ idx, tag, type, label, href }});
    idx += 1;
  }}

  const text = (document.body?.innerText || '')
    .replace(/\n{{3,}}/g, '\n\n')
    .trim()
    .slice(0, {MAX_PAGE_TEXT});

  return {{
    ok: true,
    url: location.href,
    title: document.title,
    text,
    elements: interactive
  }};
}})()"#
    )
}

fn read_snapshot(app: &AppHandle, state: &BrowserState, win: &WebviewWindow) -> Value {
    wait_until_ready_once(state, Duration::from_secs(6));
    let js = read_page_js();
    for attempt in 0..3 {
        match eval_json(app, win, &js) {
            Ok(mut val) if val.get("ok").and_then(Value::as_bool) == Some(true) => {
                if let Some(u) = val.get("url").and_then(|v| v.as_str()) {
                    if let Ok(mut guard) = state.last_url.lock() {
                        *guard = u.to_string();
                    }
                }
                if let Some(t) = val.get("title").and_then(|v| v.as_str()) {
                    if let Ok(mut guard) = state.last_title.lock() {
                        *guard = t.to_string();
                    }
                }
                if let Some(obj) = val.as_object_mut() {
                    obj.insert("engine".to_string(), json!("tauri-webview"));
                }
                return val;
            }
            Ok(_) | Err(_) if attempt < 2 => {
                std::thread::sleep(Duration::from_millis(250));
            }
            Err(err) => {
                return json!({ "ok": false, "error": err });
            }
            _ => {}
        }
    }
    json!({ "ok": false, "error": "Не удалось прочитать страницу в WebView" })
}

pub fn status_json(app: &AppHandle, state: &BrowserState) -> Value {
    let running = app.get_webview_window(BROWSER_LABEL).is_some();
    let visible = if running {
        state.visible.lock().map(|v| *v).unwrap_or(false)
    } else {
        false
    };
    let url = app
        .get_webview_window(BROWSER_LABEL)
        .and_then(|w| w.url().ok())
        .map(|u| u.to_string())
        .or_else(|| state.last_url.lock().ok().map(|u| u.clone()));
    let title = state.last_title.lock().ok().map(|t| t.clone());
    let loading = running && state.load_sync.0.lock().map(|load| load.loading).unwrap_or(false);

    json!({
        "ok": true,
        "running": running,
        "visible": visible,
        "loading": loading,
        "url": url,
        "title": title,
        "engine": "tauri-webview"
    })
}

pub fn execute_op(app: &AppHandle, state: &BrowserState, op: &str, args: &Value) -> Value {
    match op {
        "status" => status_json(app, state),

        "go" => {
            let raw = args.get("url").and_then(Value::as_str).unwrap_or_default();
            let url = match normalize_url(raw) {
                Ok(url) => url,
                Err(error) => return json!({ "ok": false, "error": error }),
            };
            match ensure_window(app, state, Some(true), Some(url.as_str())) {
                Ok((win, created)) => {
                    if !created {
                        if let Err(error) = win.navigate(url) {
                            return json!({ "ok": false, "error": error.to_string() });
                        }
                    }
                    status_json(app, state)
                }
                Err(error) => json!({ "ok": false, "error": error }),
            }
        }

        "reload" | "history_back" => {
            let Some(win) = app.get_webview_window(BROWSER_LABEL) else {
                return json!({ "ok": false, "error": "Браузер не открыт." });
            };
            let result = if op == "reload" { win.reload() } else { win.eval("history.back()") };
            match result {
                Ok(()) => status_json(app, state),
                Err(error) => json!({ "ok": false, "error": error.to_string() }),
            }
        }

        "close" => {
            state.destroying.store(true, Ordering::Relaxed);
            if let Some(win) = app.get_webview_window(BROWSER_LABEL) {
                let _ = on_main_thread_sync(app, move |_| {
                    let _ = win.destroy();
                    Ok(())
                });
            }
            if let Ok(mut v) = state.visible.lock() {
                *v = false;
            }
            if let Ok(mut guard) = state.load_sync.0.lock() {
                guard.loading = false;
                guard.loaded_once = false;
            }
            emit_status_event(app, state);
            let last_url = state.last_url.lock().ok().map(|u| u.clone());
            json!({ "ok": true, "running": false, "visible": false, "url": last_url, "engine": "tauri-webview" })
        }

        "takeover" => {
            let visible = args.get("visible").and_then(|v| v.as_bool()).unwrap_or(true);
            if !visible && app.get_webview_window(BROWSER_LABEL).is_none() {
                return status_json(app, state);
            }
            let url_arg = args.get("url").and_then(|v| v.as_str()).map(str::trim).filter(|s| !s.is_empty());
            let prev_seq = state.load_sync.0.lock().map(|g| g.seq).unwrap_or(0);

            match ensure_window(app, state, Some(visible), url_arg) {
                Ok((win, created)) => {
                    if let Some(u) = url_arg {
                        if !created {
                            match normalize_url(u) {
                                Ok(parsed) => {
                                    if let Err(error) = win.navigate(parsed) {
                                        return json!({ "ok": false, "error": error.to_string() });
                                    }
                                    wait_for_load(state, prev_seq, Duration::from_secs(10));
                                }
                                Err(err) => return json!({ "ok": false, "error": err }),
                            }
                        } else {
                            wait_for_load(state, prev_seq, Duration::from_secs(10));
                        }
                    }
                    status_json(app, state)
                }
                Err(err) => json!({ "ok": false, "error": err }),
            }
        }

        "open" => {
            let raw_url = args.get("url").and_then(|v| v.as_str()).unwrap_or("");
            let parsed = match normalize_url(raw_url) {
                Ok(u) => u,
                Err(err) => return json!({ "ok": false, "error": err }),
            };
            let visible_opt = args.get("visible").and_then(|v| v.as_bool());
            let prev_seq = state.load_sync.0.lock().map(|g| g.seq).unwrap_or(0);

            match ensure_window(app, state, visible_opt, Some(parsed.as_str())) {
                Ok((win, created)) => {
                    if !created {
                        if let Err(err) = win.navigate(parsed) {
                            return json!({ "ok": false, "error": format!("Navigate error: {err}") });
                        }
                    }
                    wait_for_load(state, prev_seq, Duration::from_secs(12));
                    read_snapshot(app, state, &win)
                }
                Err(err) => json!({ "ok": false, "error": err }),
            }
        }

        "read" => match ensure_window(app, state, None, None) {
            Ok((win, _)) => read_snapshot(app, state, &win),
            Err(err) => json!({ "ok": false, "error": err }),
        },

        "click" => {
            let target = args.get("target").and_then(|v| v.as_str()).unwrap_or("");
            let win = match ensure_window(app, state, None, None) {
                Ok((w, _)) => w,
                Err(err) => return json!({ "ok": false, "error": err }),
            };
            let q = serde_json::to_string(target.trim()).unwrap_or_else(|_| "\"\"".to_string());
            let js = format!(
                r#"(() => {{
  const q = {q};
  let el = null;
  const idxMatch = q.match(/^#?(\d+)$/);
  if (idxMatch) el = document.querySelector(`[data-hoshi-idx="${{idxMatch[1]}}"]`);
  if (!el) {{ try {{ el = document.querySelector(q); }} catch {{}} }}
  if (!el) {{
    const low = q.toLowerCase();
    for (const cand of document.querySelectorAll('a, button, [role="button"], input[type="submit"]')) {{
      const txt = (cand.innerText || cand.value || cand.getAttribute('aria-label') || '').toLowerCase();
      if (txt.includes(low)) {{ el = cand; break; }}
    }}
  }}
  if (!el) return {{ clicked: false, error: 'Элемент не найден: ' + q }};
  el.scrollIntoView({{ block: 'center' }});
  el.click();
  return {{ clicked: true }};
}})()"#
            );
            let prev_seq = state.load_sync.0.lock().map(|g| g.seq).unwrap_or(0);
            match eval_json(app, &win, &js) {
                Ok(v) if v.get("clicked").and_then(|b| b.as_bool()) == Some(true) => {
                    std::thread::sleep(Duration::from_millis(700));
                    let loading_now = state.load_sync.0.lock().map(|g| g.loading).unwrap_or(false);
                    if loading_now {
                        wait_for_load(state, prev_seq, Duration::from_secs(8));
                    }
                    let mut snap = read_snapshot(app, state, &win);
                    if let Some(obj) = snap.as_object_mut() {
                        obj.insert("clicked".to_string(), json!(target));
                    }
                    snap
                }
                Ok(v) => json!({ "ok": false, "error": v.get("error").and_then(|e| e.as_str()).unwrap_or("Не удалось кликнуть") }),
                Err(err) => json!({ "ok": false, "error": err }),
            }
        }

        "type" => {
            let target = args.get("target").and_then(|v| v.as_str()).unwrap_or("");
            let text = args.get("text").and_then(|v| v.as_str()).unwrap_or("");
            let submit = args.get("submit").and_then(|v| v.as_bool()).unwrap_or(false);
            let win = match ensure_window(app, state, None, None) {
                Ok((w, _)) => w,
                Err(err) => return json!({ "ok": false, "error": err }),
            };
            let q = serde_json::to_string(target.trim()).unwrap_or_else(|_| "\"\"".to_string());
            let val = serde_json::to_string(text).unwrap_or_else(|_| "\"\"".to_string());
            let js = format!(
                r#"(() => {{
  const q = {q};
  const val = {val};
  let el = null;
  const idxMatch = q.match(/^#?(\d+)$/);
  if (idxMatch) el = document.querySelector(`[data-hoshi-idx="${{idxMatch[1]}}"]`);
  if (!el) {{ try {{ el = document.querySelector(q); }} catch {{}} }}
  if (!el) {{
    const low = q.toLowerCase();
    for (const cand of document.querySelectorAll('input, textarea')) {{
      const hint = (cand.getAttribute('placeholder') || cand.getAttribute('aria-label') || cand.getAttribute('name') || '').toLowerCase();
      if (hint.includes(low)) {{ el = cand; break; }}
    }}
  }}
  if (!el) return {{ typed: false, error: 'Поле ввода не найдено: ' + q }};
  el.focus();
  const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
  if (setter) setter.call(el, val); else el.value = val;
  el.dispatchEvent(new Event('input', {{ bubbles: true }}));
  el.dispatchEvent(new Event('change', {{ bubbles: true }}));
  if ({submit}) {{
    const form = el.closest('form');
    if (form && typeof form.requestSubmit === 'function') form.requestSubmit();
    else if (form) form.submit();
    else el.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Enter', bubbles: true }}));
  }}
  return {{ typed: true }};
}})()"#
            );
            let prev_seq = state.load_sync.0.lock().map(|g| g.seq).unwrap_or(0);
            match eval_json(app, &win, &js) {
                Ok(v) if v.get("typed").and_then(|b| b.as_bool()) == Some(true) => {
                    std::thread::sleep(Duration::from_millis(if submit { 750 } else { 200 }));
                    let loading_now = state.load_sync.0.lock().map(|g| g.loading).unwrap_or(false);
                    if loading_now {
                        wait_for_load(state, prev_seq, Duration::from_secs(8));
                    }
                    read_snapshot(app, state, &win)
                }
                Ok(v) => json!({ "ok": false, "error": v.get("error").and_then(|e| e.as_str()).unwrap_or("Не удалось ввести текст") }),
                Err(err) => json!({ "ok": false, "error": err }),
            }
        }

        "scroll" => {
            let dir = args
                .get("direction")
                .and_then(|v| v.as_str())
                .unwrap_or("down")
                .trim()
                .to_lowercase();
            let win = match ensure_window(app, state, None, None) {
                Ok((w, _)) => w,
                Err(err) => return json!({ "ok": false, "error": err }),
            };
            let expr = match dir.as_str() {
                "up" => "(() => { window.scrollBy(0, -Math.round(window.innerHeight * 0.8)); return true; })()",
                "top" => "(() => { window.scrollTo(0, 0); return true; })()",
                "bottom" => "(() => { window.scrollTo(0, document.body.scrollHeight); return true; })()",
                _ => "(() => { window.scrollBy(0, Math.round(window.innerHeight * 0.8)); return true; })()",
            };
            let _ = eval_json(app, &win, expr);
            std::thread::sleep(Duration::from_millis(200));
            read_snapshot(app, state, &win)
        }

        "back" => {
            let win = match ensure_window(app, state, None, None) {
                Ok((w, _)) => w,
                Err(err) => return json!({ "ok": false, "error": err }),
            };
            let prev_seq = state.load_sync.0.lock().map(|g| g.seq).unwrap_or(0);
            let _ = eval_json(app, &win, "(() => { history.back(); return true; })()");
            std::thread::sleep(Duration::from_millis(650));
            let loading_now = state.load_sync.0.lock().map(|g| g.loading).unwrap_or(false);
            if loading_now {
                wait_for_load(state, prev_seq, Duration::from_secs(6));
            }
            read_snapshot(app, state, &win)
        }

        _ => json!({ "ok": false, "error": format!("unknown browser op: {op}") }),
    }
}
