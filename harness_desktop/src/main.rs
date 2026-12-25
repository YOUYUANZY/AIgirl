#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod activate;
mod tray;

use std::env;
use std::fs::{self, OpenOptions};
use std::io::{self, BufRead, BufReader, Write};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{mpsc, Mutex};
use std::time::{Duration, Instant};
use tauri::webview::DownloadEvent;
use tauri::{Manager, RunEvent, WebviewUrl, WebviewWindowBuilder, WindowEvent};

struct Backend(Mutex<Child>);

fn update_session() -> Option<PathBuf> {
    option_env!("AIGIRL_RELEASE_BUILD")?;
    env::var_os("AIGIRL_LAUNCH_DIR").map(PathBuf::from)
}

impl Backend {
    fn command(&self, command: &[u8]) -> bool {
        self.0.lock().ok().and_then(|mut child| child.stdin.as_mut()?.write_all(command).ok()).is_some()
    }

    fn request_shutdown(&self) {
        if let Ok(mut child) = self.0.lock() {
            // 宿主读到标准输入 EOF 后进入正常退出流程。
            drop(child.stdin.take());
        }
    }

    fn shutdown(&self) {
        self.request_shutdown();
        if let Ok(mut child) = self.0.lock() {
            // 给 HTTP 请求和插件清理留出退出时间，同时防止桌面因插件阻塞无法退出。
            let deadline = Instant::now() + Duration::from_secs(10);
            while let Ok(status) = child.try_wait() {
                if let Some(exit) = status {
                    // 只有正常退完的宿主才能授权启动器继续下一步。
                    if let Some(dir) = update_session().filter(|_| exit.success()) {
                        if dir.join("request.json").is_file() {
                            let _ = fs::write(dir.join("stopped"), b"ok");
                        }
                    }
                    break;
                }
                if Instant::now() >= deadline {
                    let _ = child.kill();
                    let _ = child.wait();
                    break;
                }
                std::thread::sleep(Duration::from_millis(25));
            }
        }
    }
}

impl Drop for Backend {
    fn drop(&mut self) {
        self.shutdown();
    }
}

fn project_root() -> io::Result<PathBuf> {
    let binary = env::current_exe()?;
    if let Some(parent) = binary.parent() {
        if parent.join("harness_host").join("__main__.py").is_file() {
            return Ok(parent.to_path_buf());
        }
    }
    // 发行版只使用安装目录中的宿主，避免把编译机路径编入可执行文件。
    if option_env!("AIGIRL_RELEASE_BUILD").is_some() {
        return Err(io::Error::new(
            io::ErrorKind::NotFound,
            "安装目录缺少 harness_host，请重新安装 AIgirl",
        ));
    }
    let source = Path::new(env!("CARGO_MANIFEST_DIR")).join("..");
    source.canonicalize()
}

fn data_root(root: &Path) -> Result<PathBuf, Box<dyn std::error::Error>> {
    if let Some(path) = env::var_os("HARNESS_DATA_ROOT") {
        let path = PathBuf::from(path);
        return Ok(if path.is_absolute() {
            path
        } else {
            env::current_dir()?.join(path)
        });
    }
    let config = fs::read_to_string(root.join("config.toml"))?.parse::<toml::Table>()?;
    let path = config
        .get("harness_host")
        .and_then(|section| section.get("data_root"))
        .and_then(toml::Value::as_str)
        .ok_or_else(|| {
            io::Error::new(io::ErrorKind::InvalidData, "harness_host.data_root missing")
        })?;
    Ok(root.join(path))
}

fn start_backend(root: &Path, data: &Path, handle: tauri::AppHandle) -> io::Result<(Backend, String)> {
    let logs = data.join("logs");
    fs::create_dir_all(&logs)?;
    let stderr = OpenOptions::new()
        .create(true)
        .append(true)
        .open(logs.join("host.log"))?;
    let python = env::var_os("HARNESS_PYTHON").unwrap_or_else(|| "python".into());
    let mut command = Command::new(python);
    command.env_remove("AIGIRL_DESKTOP");
    if update_session().is_some() {
        command.env("AIGIRL_DESKTOP", "1");
    }
    let mut child = command
        .args(["-B", "-m", "harness_host", "--watch-parent", "--data-root"])
        .arg(data)
        .current_dir(root)
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::from(stderr))
        .creation_flags(0x0800_0000)
        .spawn()?;

    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| io::Error::other("host stdout missing"))?;
    let backend = Backend(Mutex::new(child));
    let (ready, receiver) = mpsc::sync_channel(1);
    std::thread::spawn(move || {
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            if line == "HARNESS_RESTART" && update_session().is_some() {
                handle.exit(0);
            } else if let Some(payload) = line.strip_prefix("HARNESS_TRAY ") {
                if let Ok(data) = serde_json::from_str(payload) {
                    let _ = handle.run_on_main_thread(move || tray::receive(data));
                }
            } else if line == "HARNESS_IN_USE" {
                let _ = ready.send(Err(io::Error::new(
                    io::ErrorKind::AddrInUse,
                    "这个数据目录已有运行中的实例，请返回已打开的窗口。",
                )));
            } else if let Some(address) = line.strip_prefix("HARNESS_URL http://127.0.0.1:") {
                if let Ok(port) = address.parse::<u16>() {
                    let _ = ready.send(Ok(format!("http://127.0.0.1:{port}")));
                }
            }
        }
        let _ = handle.run_on_main_thread(tray::disconnected);
    });
    let url = receiver
        .recv_timeout(Duration::from_secs(30))
        .map_err(|_| {
            io::Error::other(format!(
                "原生宿主启动失败，查看 {}",
                logs.join("host.log").display()
            ))
        })??;
    Ok((backend, url))
}

fn main() {
    if let Ok(root) = project_root() {
        if data_root(&root).is_ok_and(|data| activate::existing(&data)) {
            return;
        }
    }
    tauri::Builder::default()
        .setup(|app| {
            let root = project_root()?;
            let data = data_root(&root)?;
            let trial = update_session().filter(|path| path.join("trial.json").is_file());
            match start_backend(&root, &data, app.handle().clone()) {
                Ok((backend, url)) => {
                    let origin = serde_json::to_string(&url)?;
                    let nonce = trial.as_ref().and_then(|path| path.file_name()?.to_str());
                    let session = serde_json::to_string(&nonce)?;
                    let download_prefix = format!("blob:{url}/");
                    let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::External(url.parse()?))
                        .title("AIgirl Harness")
                        .inner_size(1100.0, 760.0)
                        .min_inner_size(600.0, 440.0)
                        .data_directory(data.join("webview"))
                        .initialization_script_for_all_frames(r#"
                            if (window !== top) window.addEventListener("message", event => {
                                if (event.source !== parent || event.data?.type !== "harness:hide") return;
                                document.querySelectorAll("audio,video").forEach(player => player.pause());
                                document.querySelectorAll("input[type=password]").forEach(key => key.value = "");
                            });
                        "#)
                        .initialization_script(format!(
                            "if (window === top && location.origin === {origin}) {{ window.harnessDesktop = true; window.harnessDownloadResults = true; window.harnessUpdateTrial = {session}; }}"
                        ))
                        .on_download(move |webview, event| {
                            if let DownloadEvent::Finished { url, path, success } = event {
                                if url.as_str().starts_with(&download_prefix) {
                                    let result = serde_json::json!({
                                        "url": url.as_str(),
                                        "path": path.map(|value| value.to_string_lossy().into_owned()),
                                        "success": success,
                                    });
                                    let _ = webview.eval(format!(
                                        "if (location.origin === {origin}) window.dispatchEvent(new CustomEvent('harness-download-finished', {{detail: {result}}}));"
                                    ));
                                }
                            }
                            true
                        })
                        .build()?;
                    app.manage(backend);
                    tray::attach(window, &data, &url);
                    if let Some(dir) = trial {
                        let handle = app.handle().clone();
                        std::thread::spawn(move || {
                            while dir.exists() && !dir.join("accepted").exists() {
                                if dir.join("abort").exists() {
                                    handle.exit(1);
                                    break;
                                }
                                std::thread::sleep(Duration::from_millis(100));
                            }
                        });
                    }
                }
                Err(error) => {
                    if let Some(dir) = trial {
                        let _ = fs::write(dir.join("abort"), b"startup");
                        app.handle().exit(1);
                        return Ok(());
                    }
                    WebviewWindowBuilder::new(app, "main", WebviewUrl::App("error.html".into()))
                        .title("AIgirl Harness · 启动失败")
                        .inner_size(720.0, 430.0)
                        .initialization_script(format!(
                            "window.harnessStartupError = {};",
                            serde_json::to_string(&error.to_string())?
                        ))
                        .build()?;
                }
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("build Harness desktop")
        .run(|app, event| {
            if let Some(backend) = app.try_state::<Backend>() {
                match event {
                    RunEvent::WindowEvent {
                        label,
                        event: WindowEvent::CloseRequested { api, .. },
                        ..
                    } if label == "main" => {
                        if tray::hide_on_close() {
                            api.prevent_close();
                        } else {
                            backend.request_shutdown();
                        }
                    }
                    RunEvent::Exit => backend.shutdown(),
                    _ => {}
                }
            }
        });
}
