#![windows_subsystem = "windows"]

use std::{env, io, path::PathBuf, process::Command};

fn main() -> io::Result<()> {
    let exe = env::current_exe()?;
    let folder = exe.parent().unwrap().join("app");
    let home = env::var_os("LOCALAPPDATA").ok_or_else(|| io::Error::other("LOCALAPPDATA unavailable"))?;
    let data = PathBuf::from(home).join("AIgirl").join("storage").join("harness_host");
    let result = Command::new(folder.join("aigirl-harness-desktop.exe"))
        .current_dir(&folder)
        .env("HARNESS_PYTHON", folder.join("python").join("python.exe"))
        .env("HARNESS_DATA_ROOT", data)
        .status()?;
    std::process::exit(result.code().unwrap_or(1));
}