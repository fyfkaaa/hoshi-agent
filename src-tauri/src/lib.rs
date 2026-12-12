mod browser;

use browser::BrowserState;
use std::{
    collections::HashMap,
    io::{BufRead, BufReader, Write},
    path::PathBuf,
    process::{ChildStdin, Command, Stdio},
    sync::{
        atomic::{AtomicU64, Ordering},
        mpsc, Arc, Mutex,
    },
};
use tauri::{Manager, WindowEvent, ipc::Channel};

struct PendingRequest {
    done: mpsc::Sender<Result<String, String>>,
    events: Option<Channel<serde_json::Value>>,
}

type PendingMap = Arc<Mutex<HashMap<String, PendingRequest>>>;

struct WorkerProcess {
    stdin: ChildStdin,
}

#[derive(Clone)]
struct WorkerState {
    worker: Arc<Mutex<Option<WorkerProcess>>>,
    pending: PendingMap,
    next_id: Arc<AtomicU64>,
    browser: BrowserState,
}

impl WorkerState {
    fn new(browser: BrowserState) -> Self {
        Self {
            worker: Arc::new(Mutex::new(None)),
            pending: Arc::new(Mutex::new(HashMap::new())),
            next_id: Arc::new(AtomicU64::new(1)),
            browser,
        }
    }
}

fn backend_path(file: &str) -> PathBuf {
    let dev_path = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join("backend")
        .join(file);
    if dev_path.exists() {
        return dev_path;
    }
    PathBuf::from("backend").join(file)
}

fn app_config_dir() -> PathBuf {
    if let Some(path) = std::env::var_os("HOSHI_CONFIG_DIR") {
        return PathBuf::from(path);
    }
    #[cfg(target_os = "windows")]
    let root = std::env::var_os("APPDATA").map(PathBuf::from).unwrap_or_else(|| {
        std::env::var_os("USERPROFILE").map(PathBuf::from).unwrap_or_else(|| PathBuf::from("."))
            .join("AppData").join("Roaming")
    });
    #[cfg(target_os = "macos")]
    let home = std::env::var_os("HOME").map(PathBuf::from).unwrap_or_else(|| PathBuf::from("."));
    #[cfg(target_os = "macos")]
    let root = home.join("Library").join("Application Support");
    #[cfg(all(unix, not(target_os = "macos")))]
    let home = std::env::var_os("HOME").map(PathBuf::from).unwrap_or_else(|| PathBuf::from("."));
    #[cfg(all(unix, not(target_os = "macos")))]
    let root = std::env::var_os("XDG_CONFIG_HOME").map(PathBuf::from).unwrap_or_else(|| home.join(".config"));
    root.join("hoshi-agent")
}

fn app_data_dir() -> PathBuf {
    if let Some(path) = std::env::var_os("HOSHI_DATA_DIR") {
        return PathBuf::from(path);
    }
    #[cfg(target_os = "windows")]
    let root = std::env::var_os("LOCALAPPDATA").or_else(|| std::env::var_os("APPDATA"))
        .map(PathBuf::from).unwrap_or_else(|| {
            std::env::var_os("USERPROFILE").map(PathBuf::from).unwrap_or_else(|| PathBuf::from("."))
                .join("AppData").join("Local")
        });
    #[cfg(target_os = "macos")]
    let home = std::env::var_os("HOME").map(PathBuf::from).unwrap_or_else(|| PathBuf::from("."));
    #[cfg(target_os = "macos")]
    let root = home.join("Library").join("Application Support");
    #[cfg(all(unix, not(target_os = "macos")))]
    let home = std::env::var_os("HOME").map(PathBuf::from).unwrap_or_else(|| PathBuf::from("."));
    #[cfg(all(unix, not(target_os = "macos")))]
    let root = std::env::var_os("XDG_DATA_HOME").map(PathBuf::from).unwrap_or_else(|| home.join(".local").join("share"));
    root.join("hoshi-agent")
}

#[cfg(windows)]
fn prepare_embedded_worker() -> Result<(PathBuf, PathBuf, PathBuf), String> {
    static NEXT_TEMP: AtomicU64 = AtomicU64::new(1);
    let suffix = NEXT_TEMP.fetch_add(1, Ordering::Relaxed);
    let root = std::env::temp_dir().join(format!("hoshi-agent-{}-{suffix}", std::process::id()));
    std::fs::create_dir_all(&root).map_err(|e| format!("Не удалось создать временную папку бэкенда: {e}"))?;

    let result = (|| {
        let bytes = include_bytes!(concat!(env!("OUT_DIR"), "/hoshi-backend-runtime.zip"));
        let mut archive = zip::ZipArchive::new(std::io::Cursor::new(bytes))
            .map_err(|e| format!("Некорректный встроенный Python-бэкенд: {e}"))?;
        for index in 0..archive.len() {
            let mut entry = archive.by_index(index).map_err(|e| format!("Не удалось прочитать бэкенд: {e}"))?;
            let Some(relative) = entry.enclosed_name().map(PathBuf::from) else {
                return Err("Встроенный бэкенд содержит небезопасный путь.".into());
            };
            let output = root.join(relative);
            if entry.is_dir() {
                std::fs::create_dir_all(&output).map_err(|e| format!("Не удалось создать папку бэкенда: {e}"))?;
            } else {
                if let Some(parent) = output.parent() {
                    std::fs::create_dir_all(parent).map_err(|e| format!("Не удалось создать папку бэкенда: {e}"))?;
                }
                let mut file = std::fs::File::create(&output).map_err(|e| format!("Не удалось извлечь бэкенд: {e}"))?;
                std::io::copy(&mut entry, &mut file).map_err(|e| format!("Не удалось извлечь бэкенд: {e}"))?;
            }
        }
        Ok((root.join("python/python.exe"), root.join("backend/worker.py")))
    })();

    match result {
        Ok((python, script)) => Ok((python, script, root)),
        Err(error) => {
            let _ = std::fs::remove_dir_all(&root);
            Err(error)
        }
    }
}

fn spawn_worker(app: tauri::AppHandle, state: WorkerState) -> Result<WorkerProcess, String> {
    #[cfg(windows)]
    let (program, script, cleanup_dir) = prepare_embedded_worker()?;
    #[cfg(not(windows))]
    let (program, script, _cleanup_dir) = (PathBuf::from("python3"), backend_path("worker.py"), PathBuf::new());

    let mut command = Command::new(program);
    command
        .arg("-u")
        .arg(script)
        .env("HOSHI_CONFIG_DIR", app_config_dir())
        .env("HOSHI_DATA_DIR", app_data_dir())
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000);
    }
    let mut child = command.spawn().map_err(|e| {
        #[cfg(windows)]
        let _ = std::fs::remove_dir_all(&cleanup_dir);
        format!("Не удалось запустить Python-бэкенд: {e}")
    })?;

    let stdin = child
        .stdin
        .take()
        .ok_or_else(|| "Worker stdin unavailable".to_string())?;
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| "Worker stdout unavailable".to_string())?;

    let worker_slot = Arc::clone(&state.worker);
    let pending_map = Arc::clone(&state.pending);
    let state_for_reader = state.clone();

    std::thread::spawn(move || {
        let reader = BufReader::new(stdout);
        for line in reader.lines().map_while(Result::ok) {
            if line.trim().is_empty() {
                continue;
            }
            let Ok(val) = serde_json::from_str::<serde_json::Value>(&line) else {
                continue;
            };

            // Внутренняя команда управления встроенным Tauri-браузером от Python-воркера
            if let Some(bcmd) = val.get("browser_cmd") {
                let call_id = bcmd
                    .get("call_id")
                    .and_then(|v| v.as_str())
                    .unwrap_or("")
                    .to_string();
                let op = bcmd
                    .get("op")
                    .and_then(|v| v.as_str())
                    .unwrap_or("")
                    .to_string();
                let args = bcmd
                    .get("args")
                    .cloned()
                    .unwrap_or_else(|| serde_json::json!({}));

                let app_c = app.clone();
                let st_c = state_for_reader.clone();
                std::thread::spawn(move || {
                    let result = browser::execute_op(&app_c, &st_c.browser, &op, &args);
                    let reply = serde_json::json!({
                        "cmd": "browser_res",
                        "call_id": call_id,
                        "result": result,
                    });
                    let _ = send_to_worker(&app_c, &st_c, &reply);
                });
                continue;
            }

            let Some(req_id) = val.get("request_id").and_then(|v| v.as_str()) else {
                continue;
            };

            if let Some(ev) = val.get("event") {
                let ev_type = ev.get("type").and_then(|v| v.as_str()).unwrap_or("");
                if let Ok(mut map) = pending_map.lock() {
                    if let Some(request) = map.get(req_id) {
                        if let Some(events) = &request.events {
                            let _ = events.send(ev.clone());
                        }
                    }
                    if matches!(ev_type, "done" | "error" | "cancelled") {
                        if let Some(request) = map.remove(req_id) {
                            let _ = request.done.send(Ok(String::new()));
                        }
                    }
                }
            } else if let Some(res) = val.get("result") {
                if let Ok(res_str) = serde_json::to_string(res) {
                    if let Ok(mut map) = pending_map.lock() {
                        if let Some(request) = map.remove(req_id) {
                            let _ = request.done.send(Ok(res_str));
                        }
                    }
                }
            }
        }

        let _ = child.wait();
        #[cfg(windows)]
        if let Err(error) = std::fs::remove_dir_all(&cleanup_dir) {
            eprintln!("Не удалось удалить временный Python-бэкенд: {error}");
        }
        if let Ok(mut slot) = worker_slot.lock() {
            *slot = None;
            if let Ok(mut map) = pending_map.lock() {
                for (_, request) in map.drain() {
                    let _ = request.done.send(Err("Процесс Python неожиданно завершился.".into()));
                }
            }
        }
    });

    Ok(WorkerProcess { stdin })
}

fn send_to_worker(
    app: &tauri::AppHandle,
    state: &WorkerState,
    msg: &serde_json::Value,
) -> Result<(), String> {
    send_worker_message(app, state, msg, None)
}

fn send_worker_message(
    app: &tauri::AppHandle,
    state: &WorkerState,
    msg: &serde_json::Value,
    request: Option<(&str, PendingRequest)>,
) -> Result<(), String> {
    let line = serde_json::to_string(msg).map_err(|e| format!("JSON encode error: {e}"))?;
    let mut guard = state
        .worker
        .lock()
        .map_err(|_| "Worker mutex poisoned".to_string())?;

    if guard.is_none() {
        *guard = Some(spawn_worker(app.clone(), state.clone())?);
    }
    let id = if let Some((id, request)) = request {
        let mut pending = state.pending.lock().map_err(|_| "Pending map poisoned")?;
        if pending.contains_key(id) {
            return Err("Запрос уже выполняется.".into());
        }
        pending.insert(id.to_string(), request);
        Some(id)
    } else {
        None
    };
    let proc = guard.as_mut().ok_or("Процесс Python не запущен.")?;
    let result = writeln!(proc.stdin, "{line}").and_then(|_| proc.stdin.flush());
    if result.is_err() {
        if let (Some(id), Ok(mut pending)) = (id, state.pending.lock()) {
            pending.remove(id);
        }
    }
    result.map_err(|e| format!("Worker write failed: {e}"))
}

fn run_script(bin: &str, file: &str, action: String, payload: String) -> Result<String, String> {
    let script = backend_path(file);
    let out = Command::new(bin)
        .arg(script)
        .arg(&action)
        .arg(&payload)
        .output()
        .map_err(|e| format!("Failed to run {bin}: {e}"))?;

    if out.status.success() {
        Ok(String::from_utf8_lossy(&out.stdout).trim().to_string())
    } else {
        Err(String::from_utf8_lossy(&out.stderr).trim().to_string())
    }
}

#[tauri::command]
async fn call_python(
    app: tauri::AppHandle,
    state: tauri::State<'_, WorkerState>,
    action: String,
    payload: String,
) -> Result<String, String> {
    let state_clone = state.inner().clone();

    // Операции встроенного Tauri-браузера выполняем напрямую в Rust без круга через Python
    if matches!(
        action.as_str(),
        "browser_status" | "browser_takeover" | "browser_close" | "browser_go" | "browser_reload" | "browser_history_back"
    ) {
        return tauri::async_runtime::spawn_blocking(move || {
            let op = action.trim_start_matches("browser_");
            let args: serde_json::Value =
                serde_json::from_str(&payload).unwrap_or_else(|_| serde_json::json!({}));
            let res = browser::execute_op(&app, &state_clone.browser, op, &args);
            Ok(res.to_string())
        })
        .await
        .map_err(|e| format!("Join error: {e}"))?;
    }

    tauri::async_runtime::spawn_blocking(move || {
        let seq = state_clone.next_id.fetch_add(1, Ordering::Relaxed);
        let req_id = format!("unary-{seq}");
        let (tx, rx) = mpsc::channel();

        let cmd = serde_json::json!({
            "id": req_id,
            "action": action,
            "payload": payload,
        });

        send_worker_message(&app, &state_clone, &cmd, Some((&req_id, PendingRequest { done: tx, events: None })))?;

        rx.recv()
            .map_err(|e| format!("Worker channel closed: {e}"))?
    })
    .await
    .map_err(|e| format!("Join error: {e}"))?
}

#[tauri::command]
async fn call_python_stream(
    app: tauri::AppHandle,
    state: tauri::State<'_, WorkerState>,
    request_id: String,
    action: String,
    payload: String,
    on_event: Channel<serde_json::Value>,
) -> Result<(), String> {
    let state_clone = state.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let (tx, rx) = mpsc::channel();
        let cmd = serde_json::json!({
            "id": request_id,
            "action": action,
            "payload": payload,
        });

        send_worker_message(&app, &state_clone, &cmd, Some((&request_id, PendingRequest { done: tx, events: Some(on_event) })))?;

        rx.recv()
            .map_err(|e| format!("Worker channel closed: {e}"))?
            .map(|_| ())
    })
    .await
    .map_err(|e| format!("Join error: {e}"))?
}

#[tauri::command]
fn stop_python_stream(
    app: tauri::AppHandle,
    state: tauri::State<'_, WorkerState>,
    request_id: String,
) -> Result<bool, String> {
    let cmd = serde_json::json!({
        "cmd": "cancel",
        "request_id": request_id,
    });
    send_to_worker(&app, state.inner(), &cmd)?;
    Ok(true)
}

#[tauri::command]
async fn call_lua(action: String, payload: String) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || run_script("lua", "app.lua", action, payload))
        .await
        .map_err(|e| format!("Join error: {e}"))?
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let browser_state = BrowserState::default();
    let worker_state = WorkerState::new(browser_state.clone());
    let setup_state = worker_state.clone();
    let exit_browser_state = browser_state.clone();

    tauri::Builder::default()
        .manage(browser_state)
        .manage(worker_state)
        .setup(move |app| {
            let handle = app.handle().clone();
            let st = setup_state.clone();
            std::thread::spawn(move || {
                if let Ok(mut guard) = st.worker.lock() {
                    if guard.is_none() {
                        if let Ok(proc) = spawn_worker(handle, st.clone()) {
                            *guard = Some(proc);
                        }
                    }
                }
            });

            if let Some(main_win) = app.get_webview_window("main") {
                let app_for_exit = app.handle().clone();
                let br_for_exit = exit_browser_state.clone();
                main_win.on_window_event(move |event| {
                    if matches!(event, WindowEvent::CloseRequested { .. } | WindowEvent::Destroyed) {
                        browser::force_close_on_app_exit(&app_for_exit, &br_for_exit);
                    }
                });
            }
            Ok(())
        })
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![
            call_python,
            call_python_stream,
            stop_python_stream,
            call_lua
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
