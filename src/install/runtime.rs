//! Extract only the versioned payload linked into this executable.
use std::fs;
use std::io::{self, Write};
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

#[path = "activate.rs"]
mod activate;
#[path = "entry.rs"]
mod entry;
#[path = "install_guard.rs"]
mod install_guard;
#[path = "installer.rs"]
mod installer;

#[cfg(target_os = "linux")]
const ARCHIVE: &[u8] = include_bytes!(env!("CCC_LINUX_ARCHIVE"));
#[cfg(not(target_os = "linux"))]
const ARCHIVE: &[u8] = include_bytes!("../../runtime/runtime.tar.gz");

struct Stage(PathBuf);
impl Drop for Stage {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn python(script: &Path) -> Command {
    let mut cmd = Command::new("/usr/bin/python3");
    cmd.args(["-E", "-s", "-B"]).arg(script);
    cmd
}

pub fn install(args: &[String]) -> io::Result<bool> {
    install_bundle(args, false)
}

pub fn restore() -> io::Result<bool> {
    install_bundle(&[], true)
}

/// Run native maintenance for the validated home: rollback when true, uninstall otherwise.
pub fn maintain(home: &Path, rollback: bool) -> io::Result<bool> {
    installer::maintain(home, rollback)
}

/// Share private staging and cleanup on return between setup and quiet restore.
fn install_bundle(args: &[String], quiet: bool) -> io::Result<bool> {
    let dir = Command::new("/usr/bin/mktemp")
        .env_clear()
        .args([
            "-d",
            if cfg!(target_os = "linux") {
                "/tmp/ccc-wave.XXXXXXXX"
            } else {
                "/private/tmp/ccc-wave.XXXXXXXX"
            },
        ])
        .output()?;
    if !dir.status.success() {
        return Err(io::Error::other("Cannot create private staging directory"));
    }
    let stage = Stage(PathBuf::from(String::from_utf8_lossy(&dir.stdout).trim()));
    let mut tar = Command::new("/usr/bin/tar")
        .env_clear()
        .current_dir(&stage.0)
        .args(["-xzf", "-"])
        .stdin(Stdio::piped())
        .spawn()?;
    let write = tar
        .stdin
        .take()
        .ok_or_else(|| io::Error::other("Missing archive stream"))?
        .write_all(ARCHIVE);
    let status = tar.wait()?;
    write?;
    if !status.success() {
        return Err(io::Error::other("Cannot unpack runtime"));
    }
    installer::run(&stage.0, args, quiet)
}

/// Exec the Rust-selected adapter route when installed, else the original preview script.
pub fn forward(root: &Path, leading: &[String], args: &[String]) -> io::Result<bool> {
    let path = root.join("scripts/ccc_preview.py");
    if !path.is_file() {
        return Err(io::Error::other("Run ccc-wave setup first"));
    }
    let argv: Vec<String> = leading.iter().chain(args).cloned().collect();
    let cwd = std::env::current_dir()
        .ok()
        .and_then(|dir| dir.into_os_string().into_string().ok());
    if let Some((adapter, route)) = entry::plan(root, &argv, cwd.as_deref()) {
        return Err(python(&adapter).args(route).exec());
    }
    Err(python(&path).args(leading).args(args).exec())
}
