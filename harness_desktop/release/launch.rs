#![windows_subsystem = "windows"]

use std::{env, io, os::windows::process::CommandExt, path::PathBuf, process::Command};

#[path = "../src/activate.rs"]
mod activate;

fn main() -> io::Result<()> {
    let exe = env::current_exe()?;
    let folder = exe.parent().unwrap().join("app");
    let home = env::var_os("LOCALAPPDATA").ok_or_else(|| io::Error::other("LOCALAPPDATA unavailable"))?;
    let data = PathBuf::from(home).join("AIgirl").join("storage").join("desktop");
    if activate::existing(&data) {
        return Ok(());
    }
    // 更新控制器始终来自安装器保留的原版，候选包不能决定是否切换。
    let result = Command::new(folder.join("python").join("python.exe"))
        .current_dir(&folder)
        .args(["-B", "-m", "harness_host.updater"])
        .env("PYTHONUTF8", "1")
        .env("HARNESS_DATA_ROOT", data)
        .creation_flags(0x0800_0000)
        .status()?;
    std::process::exit(result.code().unwrap_or(1));
}
