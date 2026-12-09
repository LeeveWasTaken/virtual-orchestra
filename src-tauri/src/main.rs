// The Virtual Orchestra's desktop shell (README.md): one window with the visualizer from app/, the pieces' data
// served by a custom protocol with HTTP Range (protocol.rs), and the Python engine as a sidecar (engine/).
//
//   virtual-orchestra [--piece <id>] [--unit <n>]
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod engine;
mod protocol;
mod settings;

use std::path::PathBuf;
use std::sync::Arc;

use serde_json::{json, Value};
use tauri::http::Response;
use tauri::{Emitter, Manager, RunEvent, State, WebviewUrl, WebviewWindowBuilder};

use engine::{Engine, Pong, RpcError};
use protocol::DataServer;
use settings::Settings;

/// Threads that answer the data protocol (VO_PROTOCOL_THREADS; 0 answers on the window's own thread).
const PROTOCOL_THREADS: usize = 4;

/// A round trip through the engine, and how it is doing: {pong, ms, running, pid, restarts, processes, jobs}.
#[tauri::command]
async fn engine_ping(engine: State<'_, Engine>) -> Result<Pong, RpcError> {
    engine.ping().await
}

/// Run one `vo` command and wait for its --json result. `job` names it for `engine:progress` events and for
/// `engine_cancel`. Rejects with {code, message, data}: -32800 when it was cancelled.
#[tauri::command]
async fn engine_run(engine: State<'_, Engine>, args: Vec<String>, job: Option<String>) -> Result<Value, RpcError> {
    engine.run(args, job).await
}

/// Cancel a running job: true when there was one.
#[tauri::command]
async fn engine_cancel(engine: State<'_, Engine>, job: String) -> Result<bool, RpcError> {
    engine.cancel(&job).await
}

/// What the shell runs with: the data root's address and folder, the engine's Python, folder and caches.
#[tauri::command]
fn shell_info(settings: State<'_, Settings>, data: State<'_, DataServer>, engine: State<'_, Engine>) -> Value {
    json!({
        "version": env!("CARGO_PKG_VERSION"),
        "dev": tauri::is_dev(),
        "dataRoot": protocol::root_url(),
        "dataDir": data.root(),
        "settings": &*settings,
        "engine": engine.status(),
    })
}

/// The page the window opens: the app, on the piece the command line names (the app has no menu of its own yet).
fn start_page() -> String {
    let args: Vec<String> = std::env::args().collect();
    let value = |name: &str| args.iter().position(|a| a == name).and_then(|i| args.get(i + 1));
    let safe = |v: &String| !v.is_empty() && v.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_');
    let mut query = Vec::new();
    for (flag, key) in [("--piece", "piece"), ("--unit", "unit")] {
        if let Some(v) = value(flag).filter(|v| safe(v)) {
            query.push(format!("{key}={v}"));
        }
    }
    if query.is_empty() {
        "index.html".into()
    } else {
        format!("index.html?{}", query.join("&"))
    }
}

fn main() {
    let app = tauri::Builder::default()
        .register_asynchronous_uri_scheme_protocol(protocol::SCHEME, |ctx, request, responder| match ctx.app_handle().try_state::<DataServer>() {
            Some(server) => server.handle(request, responder),
            None => responder.respond(Response::builder().status(503).body(Vec::new()).unwrap()),
        })
        .invoke_handler(tauri::generate_handler![engine_ping, engine_run, engine_cancel, shell_info])
        .setup(|app| {
            let settings = settings::load(&app.path().app_config_dir()?, &app.path().app_local_data_dir()?);
            let threads = std::env::var("VO_PROTOCOL_THREADS").ok().and_then(|v| v.parse().ok()).unwrap_or(PROTOCOL_THREADS);
            app.manage(DataServer::new(settings.data_dir.clone(), threads));

            let handle = app.handle().clone();
            let engine = Engine::new(
                settings.engine.clone(),
                Arc::new(move |event, payload| {
                    let _ = handle.emit(event, payload);
                }),
            );
            engine.start();
            app.manage(engine);

            // before any script of the app: where its data is, and the engine panel (shell.js)
            let config = json!({
                "dataRoot": protocol::root_url(),
                "dev": tauri::is_dev(),
                "panel": tauri::is_dev() || std::env::var_os("VO_ENGINE_PANEL").is_some(),
                "settingsError": settings.file_error,
            });
            app.manage(settings);
            let script = include_str!("shell.js").replace("__SHELL_CONFIG__", &config.to_string());
            let mut window = WebviewWindowBuilder::new(app, "main", WebviewUrl::App(start_page().into()))
                .title("Virtual Orchestra")
                .inner_size(1440.0, 900.0)
                .min_inner_size(960.0, 600.0)
                .initialization_script(&script);
            // its own WebView2 profile (the measuring scripts use a fresh one per run)
            if let Some(dir) = std::env::var_os("VO_WEBVIEW_DATA_DIR") {
                window = window.data_directory(PathBuf::from(dir));
            }
            window.build()?;
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("the shell could not start");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            // the window is gone: so is the engine, with every job it runs
            if let Some(engine) = handle.try_state::<Engine>() {
                engine.shutdown();
            }
        }
    });
}
