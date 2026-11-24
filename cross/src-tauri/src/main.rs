//! hhhh for Windows and Linux: starts the local service (the same Python backend as the
//! macOS app), shows the web interface in a window, and keeps a tray icon with the common switches.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use tauri::image::Image;
use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem, Submenu};
use tauri::tray::{TrayIcon, TrayIconBuilder};
use tauri::{AppHandle, Emitter, Manager, RunEvent, WindowEvent};

const BASE: &str = "http://127.0.0.1:62679";

struct Service(Mutex<Option<Child>>);
struct Tray {
    icon: TrayIcon,
    cards: CheckMenuItem<tauri::Wry>,
    pinned: CheckMenuItem<tauri::Wry>,
    all: CheckMenuItem<tauri::Wry>,
    on_top: CheckMenuItem<tauri::Wry>,
}

fn home() -> PathBuf {
    std::env::var(if cfg!(windows) { "USERPROFILE" } else { "HOME" }).map(PathBuf::from).unwrap_or_default()
}

/// Same rule as the backend (portable.default_data_dir).
fn data_dir() -> PathBuf {
    if let Ok(dir) = std::env::var("TASK_TRACE_DATA_DIR") {
        return PathBuf::from(dir);
    }
    if cfg!(windows) {
        std::env::var("APPDATA").map(PathBuf::from).unwrap_or_else(|_| home().join("AppData").join("Roaming")).join("TaskTrace")
    } else {
        std::env::var("XDG_DATA_HOME").map(PathBuf::from).unwrap_or_else(|_| home().join(".local").join("share")).join("tasktrace")
    }
}

fn exe(name: &str) -> String {
    if cfg!(windows) { format!("{name}.exe") } else { name.to_string() }
}

fn copy_dir(from: &Path, to: &Path) -> std::io::Result<()> {
    fs::create_dir_all(to)?;
    for entry in fs::read_dir(from)? {
        let entry = entry?;
        let target = to.join(entry.file_name());
        if fs::metadata(entry.path())?.is_dir() {
            copy_dir(&entry.path(), &target)?;
        } else {
            fs::copy(entry.path(), &target)?;
        }
    }
    Ok(())
}

/// Hooks must keep working while the app is closed or moved (an AppImage is mounted at a new
/// path on every run), so the bundled Python and the hook launcher are copied into the data folder.
fn prepare_runtime(resources: &Path, data: &Path) -> Option<PathBuf> {
    let runtime = data.join("runtime");
    let _ = fs::create_dir_all(&runtime);
    let version = env!("CARGO_PKG_VERSION");
    let marker = runtime.join("python.version");
    let bundled = resources.join("python");
    if bundled.is_dir() && fs::read_to_string(&marker).ok().as_deref() != Some(version) {
        let staging = runtime.join("python.new");
        let _ = fs::remove_dir_all(&staging);
        if copy_dir(&bundled, &staging).is_ok() {
            let _ = fs::remove_dir_all(runtime.join("python"));
            if fs::rename(&staging, runtime.join("python")).is_ok() {
                let _ = fs::write(&marker, version);
            }
        }
    }
    let launcher = resources.join("bin").join(exe("tasktrace-hook"));
    if launcher.is_file() {
        let target = runtime.join(exe("tasktrace-hook"));
        let temporary = runtime.join(exe("tasktrace-hook.new"));
        if fs::copy(&launcher, &temporary).is_ok() {
            let _ = fs::rename(&temporary, &target);
        }
    }
    let python = if cfg!(windows) { runtime.join("python").join("python.exe") } else { runtime.join("python").join("bin").join("python3") };
    #[cfg(unix)]
    {
        // Packages may drop the executable bit on resources.
        use std::os::unix::fs::PermissionsExt;
        let mut programs = vec![runtime.join(exe("tasktrace-hook"))];
        if let Ok(entries) = fs::read_dir(runtime.join("python").join("bin")) {
            programs.extend(entries.flatten().map(|e| e.path()));
        }
        for program in programs.iter().filter(|p| p.is_file()) {
            let _ = fs::set_permissions(program, fs::Permissions::from_mode(0o755));
        }
    }
    if python.is_file() {
        return Some(python);
    }
    // No bundled Python (a development build): use the system's.
    for name in ["python3", "python"] {
        if Command::new(name).arg("--version").stdout(Stdio::null()).stderr(Stdio::null()).status().map(|s| s.success()).unwrap_or(false) {
            return Some(PathBuf::from(name));
        }
    }
    None
}

fn health() -> Option<Value> {
    ureq::get(&format!("{BASE}/api/health")).timeout(Duration::from_millis(1500)).call().ok()?.into_json().ok()
}

fn stop(pid: i64) {
    let pid = pid.to_string();
    if cfg!(windows) {
        let _ = Command::new("taskkill").args(["/PID", &pid, "/F"]).status();
    } else {
        let _ = Command::new("kill").arg(&pid).status();
    }
}

/// An AppImage's launcher points PYTHONHOME, LD_LIBRARY_PATH and the like into the image, for the window's
/// sake. Programs we start are not part of the image: with those set, the bundled Python cannot find its
/// own standard library, and the user's programs would load the image's libraries.
fn outside_app_image(command: &mut Command) {
    command.env_remove("PYTHONHOME").env_remove("PYTHONPATH");
    let Some(image) = std::env::var_os("APPDIR").map(PathBuf::from) else { return };
    for name in [
        "LD_LIBRARY_PATH", "PATH", "XDG_DATA_DIRS", "PERLLIB", "QT_PLUGIN_PATH", "GSETTINGS_SCHEMA_DIR",
        "GST_PLUGIN_SYSTEM_PATH", "GST_PLUGIN_SYSTEM_PATH_1_0", "GTK_PATH", "GTK_EXE_PREFIX", "GTK_DATA_PREFIX",
        "GTK_IM_MODULE_FILE", "GDK_PIXBUF_MODULE_FILE", "GIO_EXTRA_MODULES",
    ] {
        let Some(value) = std::env::var_os(name) else { continue };
        let kept: Vec<PathBuf> = std::env::split_paths(&value).filter(|p| !p.as_os_str().is_empty() && !p.starts_with(&image)).collect();
        match std::env::join_paths(kept) {
            Ok(joined) if !joined.is_empty() => command.env(name, joined),
            _ => command.env_remove(name),
        };
    }
}

fn start_service(resources: &Path, data: &Path) -> Option<Child> {
    let build = fs::read_to_string(resources.join("companion").join("BUILD")).unwrap_or_default().trim().to_string();
    if let Some(found) = health() {
        if found["service"] == "task-trace" && (build.is_empty() || found["build"].as_str() == Some(build.as_str())) {
            return None; // Already running this build.
        }
        if found["service"] == "task-trace" {
            if let Some(pid) = found["pid"].as_i64() {
                stop(pid); // A service left by an older build.
                std::thread::sleep(Duration::from_millis(1500));
            }
        }
    }
    let python = prepare_runtime(resources, data)?;
    let _ = fs::create_dir_all(data);
    let log = fs::File::create(data.join("service.log")).ok();
    let mut command = Command::new(&python);
    command
        .arg(resources.join("companion").join("companion.py"))
        .args(["--port", "62679"])
        .env("TASK_TRACE_PYTHON", &python)
        .env("TASK_TRACE_HOOK_LAUNCHER", data.join("runtime").join(exe("tasktrace-hook")))
        .stdin(Stdio::null());
    outside_app_image(&mut command);
    if let Some(log) = log {
        if let Ok(copy) = log.try_clone() {
            command.stdout(copy);
        }
        command.stderr(log);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // No console window.
    }
    let child = command.spawn().ok()?;
    let deadline = Instant::now() + Duration::from_secs(15);
    while Instant::now() < deadline && health().is_none() {
        std::thread::sleep(Duration::from_millis(200));
    }
    Some(child)
}

/// The interface talks to the local service through here (same API as the macOS app).
#[tauri::command]
fn api(method: String, path: String, body: Option<Value>) -> Result<Value, String> {
    if !path.starts_with("/api/") {
        return Err("invalid path".into());
    }
    let url = format!("{BASE}{path}");
    let request = if method == "GET" { ureq::get(&url) } else { ureq::post(&url).set("Origin", BASE) };
    let request = request.timeout(Duration::from_secs(30));
    let response = if method == "GET" { request.call() } else { request.send_json(body.unwrap_or_else(|| json!({}))) };
    match response {
        Ok(response) => response.into_json::<Value>().map_err(|e| e.to_string()),
        Err(ureq::Error::Status(_, response)) => {
            let text = response.into_string().unwrap_or_default();
            Err(serde_json::from_str::<Value>(&text).ok().and_then(|v| v["error"].as_str().map(String::from)).unwrap_or(text))
        }
        Err(error) => Err(error.to_string()),
    }
}

#[tauri::command]
fn open_path(path: String) -> Result<(), String> {
    let program = if cfg!(windows) { "explorer" } else { "xdg-open" };
    let mut command = Command::new(program);
    command.arg(path);
    outside_app_image(&mut command);
    command.spawn().map(|_| ()).map_err(|e| e.to_string())
}

/// Two dots joined by a curve — a trace; dashed while task card updates are off.
fn trace_icon(dashed: bool) -> Image<'static> {
    const SIZE: usize = 32;
    let mut rgba = vec![0u8; SIZE * SIZE * 4];
    let mut stamp = |x: f32, y: f32, radius: f32| {
        for py in 0..SIZE {
            for px in 0..SIZE {
                let d = ((px as f32 + 0.5 - x).powi(2) + (py as f32 + 0.5 - y).powi(2)).sqrt();
                let alpha = (radius + 0.5 - d).clamp(0.0, 1.0);
                let i = (py * SIZE + px) * 4;
                let a = (alpha * 255.0) as u8;
                if a > rgba[i + 3] {
                    rgba[i] = 0x80;
                    rgba[i + 1] = 0x86;
                    rgba[i + 2] = 0x90;
                    rgba[i + 3] = a;
                }
            }
        }
    };
    let (p0, p1, p2, p3) = ((7.0, 8.0), (25.0, 4.0), (7.0, 28.0), (25.0, 24.0));
    let steps = 160;
    for step in 0..=steps {
        let t = step as f32 / steps as f32;
        if dashed && (step / 12) % 2 == 1 {
            continue;
        }
        let u = 1.0 - t;
        let x = u * u * u * p0.0 + 3.0 * u * u * t * p1.0 + 3.0 * u * t * t * p2.0 + t * t * t * p3.0;
        let y = u * u * u * p0.1 + 3.0 * u * u * t * p1.1 + 3.0 * u * t * t * p2.1 + t * t * t * p3.1;
        stamp(x, y, 1.4);
    }
    stamp(p0.0, p0.1, 3.4);
    stamp(p3.0, p3.1, 3.4);
    Image::new_owned(rgba, SIZE as u32, SIZE as u32)
}

fn post(path: &str, body: Value) {
    let _ = api("POST".into(), path.into(), Some(body));
}

/// Read the current settings, change the "ai" part, write them back.
fn change_ai(change: impl FnOnce(&mut Value)) {
    if let Ok(mut settings) = api("GET".into(), "/api/settings".into(), None) {
        change(&mut settings["ai"]);
        post("/api/settings", settings);
    }
}

fn refresh_tray(app: &AppHandle) {
    let Some(tray) = app.try_state::<Tray>() else { return };
    if let Ok(settings) = api("GET".into(), "/api/settings".into(), None) {
        let enabled = settings["ai"]["enabled"].as_bool().unwrap_or(true);
        let scope = settings["ai"]["scope"].as_str().unwrap_or("all");
        let _ = tray.cards.set_checked(enabled);
        let _ = tray.pinned.set_checked(scope == "pinned");
        let _ = tray.all.set_checked(scope == "all");
        let _ = tray.pinned.set_enabled(enabled);
        let _ = tray.all.set_enabled(enabled);
        let _ = tray.icon.set_icon(Some(trace_icon(!enabled)));
    }
}

fn english() -> bool {
    api("GET".into(), "/api/settings".into(), None)
        .ok()
        .and_then(|s| s["ai"]["language"].as_str().map(|l| l == "en"))
        .unwrap_or(false)
}

fn toggle_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        if window.is_visible().unwrap_or(false) {
            let _ = window.hide();
        } else {
            let _ = window.show();
            let _ = window.set_focus();
        }
    }
}

fn main() {
    tauri::Builder::default()
        // Opening the app again shows the running one instead of starting a second.
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.show();
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .manage(Service(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![api, open_path])
        .setup(|app| {
            let resources = app.path().resource_dir()?;
            let data = data_dir();
            let child = start_service(&resources, &data);
            *app.state::<Service>().0.lock().unwrap() = child;

            let en = english();
            let t = |zh: &'static str, e: &'static str| if en { e } else { zh };
            let cards = CheckMenuItem::with_id(app, "cards", t("启用任务卡更新", "Update task cards"), true, true, None::<&str>)?;
            let pinned = CheckMenuItem::with_id(app, "scope-pinned", t("固定的任务", "Pinned tasks"), true, false, None::<&str>)?;
            let all = CheckMenuItem::with_id(app, "scope-all", t("所有任务", "All tasks"), true, true, None::<&str>)?;
            let scope = Submenu::with_items(app, t("维护范围", "Cards for"), true, &[&pinned, &all])?;
            let on_top = CheckMenuItem::with_id(app, "on-top", t("悬浮置顶", "Keep on top"), true, false, None::<&str>)?;
            let menu = Menu::with_items(app, &[
                &cards,
                &scope,
                &PredefinedMenuItem::separator(app)?,
                &MenuItem::with_id(app, "toggle", t("显示 / 隐藏", "Show / Hide"), true, None::<&str>)?,
                &on_top,
                &PredefinedMenuItem::separator(app)?,
                &MenuItem::with_id(app, "settings", t("设置…", "Settings…"), true, None::<&str>)?,
                &MenuItem::with_id(app, "detect", t("重新检测 AI 工具", "Detect AI tools again"), true, None::<&str>)?,
                &MenuItem::with_id(app, "folder", t("打开数据文件夹", "Open data folder"), true, None::<&str>)?,
                &PredefinedMenuItem::separator(app)?,
                &MenuItem::with_id(app, "quit", t("退出", "Quit"), true, None::<&str>)?,
            ])?;
            let icon = TrayIconBuilder::with_id("trace")
                .icon(trace_icon(false))
                .tooltip("hhhh")
                .menu(&menu)
                .on_menu_event(|app, event| {
                    let app = app.clone();
                    let id = event.id().as_ref().to_string();
                    std::thread::spawn(move || {
                        match id.as_str() {
                            "cards" => change_ai(|ai| { let on = ai["enabled"].as_bool().unwrap_or(true); ai["enabled"] = json!(!on); }),
                            "scope-pinned" => change_ai(|ai| ai["scope"] = json!("pinned")),
                            "scope-all" => change_ai(|ai| ai["scope"] = json!("all")),
                            "toggle" => toggle_window(&app),
                            "on-top" => {
                                if let (Some(window), Some(tray)) = (app.get_webview_window("main"), app.try_state::<Tray>()) {
                                    let on = !window.is_always_on_top().unwrap_or(false);
                                    let _ = window.set_always_on_top(on);
                                    let _ = tray.on_top.set_checked(on);
                                }
                            }
                            "settings" => {
                                if let Some(window) = app.get_webview_window("main") {
                                    let _ = window.show();
                                    let _ = window.set_focus();
                                }
                                let _ = app.emit("open-settings", ());
                            }
                            "detect" => post("/api/redetect", json!({})),
                            "folder" => { let _ = open_path(data_dir().to_string_lossy().to_string()); }
                            "quit" => app.exit(0),
                            _ => {}
                        }
                        refresh_tray(&app);
                    });
                })
                .build(app)?;
            app.manage(Tray { icon, cards, pinned, all, on_top });
            refresh_tray(app.handle());
            Ok(())
        })
        .on_window_event(|window, event| {
            // Closing the window keeps hhhh running in the tray.
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .build(tauri::generate_context!())
        .expect("hhhh could not start")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                if let Some(mut child) = app.state::<Service>().0.lock().unwrap().take() {
                    let _ = child.kill();
                }
            }
        });
}
