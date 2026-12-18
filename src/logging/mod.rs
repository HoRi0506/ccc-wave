use std::fs::{self, OpenOptions};
use std::io::{self, Read, Write};
use std::os::unix::fs::{MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::Path;

#[path = "build_guard.rs"]
mod build_guard;

const FLAG: &str = "diagnostics.enabled";
const LOG: &str = "diagnostics.jsonl";
const GUARD: &str = "scripts/ccc_preview.py";

#[cfg(target_os = "macos")]
const O_NOFOLLOW: i32 = 0x0100;
#[cfg(target_os = "macos")]
const O_NONBLOCK: i32 = 0x0004;
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
const O_NOFOLLOW: i32 = 0o400_000;
#[cfg(all(target_os = "linux", target_arch = "aarch64"))]
const O_NOFOLLOW: i32 = 0o100_000;
#[cfg(target_os = "linux")]
const O_NONBLOCK: i32 = 0o4000;

unsafe extern "C" {
    fn getuid() -> u32;
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode {
    Status,
    On,
    Off,
}

pub fn parse(args: &[String]) -> Option<Mode> {
    match args {
        [] => Some(Mode::Status),
        [mode] if mode == "on" => Some(Mode::On),
        [mode] if mode == "off" => Some(Mode::Off),
        _ => None,
    }
}

pub fn csetup_mode(args: &[String]) -> Option<Mode> {
    match args {
        [cmd, sub, rest @ ..] if cmd == "csetup" && sub == "logging" => parse(rest),
        _ => None,
    }
}

pub fn command(base: &Path, root: &Path, mode: Mode) -> io::Result<bool> {
    if !root.join(GUARD).is_file() {
        return Err(io::Error::other("Run ccc-wave setup first"));
    }
    let _lease = build_guard::acquire(root)?;
    // SAFETY: getuid has no preconditions, touches no memory and cannot fail.
    let uid = unsafe { getuid() };
    let enabled = configure(base, uid, mode)?;
    let log = base.join(LOG);
    let log_exists = log.exists();
    print!("{}", report(enabled, &log, log_exists));
    Ok(true)
}

/// Applies an installer-supplied diagnostics value. The caller holds the
/// installer lock, so no build lease is taken here.
pub(crate) fn apply_install_value(base: &Path, value: Option<&str>, quiet: bool) -> io::Result<()> {
    let mode = value_mode(value).ok_or_else(|| io::Error::other("Unknown logging value"))?;
    // SAFETY: getuid has no preconditions, touches no memory and cannot fail.
    let uid = unsafe { getuid() };
    let enabled = configure(base, uid, mode)?;
    if !quiet {
        let log = base.join(LOG);
        let log_exists = log.exists();
        print!("{}", report(enabled, &log, log_exists));
    }
    Ok(())
}

fn value_mode(value: Option<&str>) -> Option<Mode> {
    match value {
        None => Some(Mode::Status),
        Some("on") => Some(Mode::On),
        Some("off") => Some(Mode::Off),
        Some(_) => None,
    }
}

fn configure(base: &Path, uid: u32, mode: Mode) -> io::Result<bool> {
    if !dir_is_safe(base, uid) {
        return Err(io::Error::other("Diagnostics directory is unsafe"));
    }
    let flag = base.join(FLAG);
    let enabled = is_enabled(&flag);
    match mode {
        Mode::Status => Ok(enabled),
        Mode::On if enabled => Ok(true),
        Mode::On => enable(&flag)
            .map(|()| true)
            .map_err(|_| io::Error::other("Could not enable diagnostics")),
        Mode::Off if enabled => fs::remove_file(&flag)
            .map(|()| false)
            .map_err(|_| io::Error::other("Could not disable diagnostics")),
        Mode::Off => Ok(false),
    }
}

fn dir_is_safe(base: &Path, uid: u32) -> bool {
    let Ok(meta) = fs::symlink_metadata(base) else {
        return false;
    };
    meta.is_dir()
        && meta.uid() == uid
        && (meta.mode() & 0o7777) == 0o700
        && base.canonicalize().is_ok_and(|real| real == base)
}

fn is_enabled(flag: &Path) -> bool {
    let Ok(file) = OpenOptions::new()
        .read(true)
        .custom_flags(O_NOFOLLOW | O_NONBLOCK)
        .open(flag)
    else {
        return false;
    };
    if !file
        .metadata()
        .is_ok_and(|meta| meta.file_type().is_file() && meta.len() == 2)
    {
        return false;
    }
    let mut bytes = Vec::with_capacity(3);
    file.take(3).read_to_end(&mut bytes).is_ok() && bytes == b"on"
}

fn enable(flag: &Path) -> io::Result<()> {
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .custom_flags(O_NOFOLLOW | O_NONBLOCK)
        .open(flag)?;
    let result = file
        .set_permissions(fs::Permissions::from_mode(0o600))
        .and_then(|()| file.write_all(b"on"));
    if result.is_err() {
        let _ = fs::remove_file(flag);
    }
    result
}

fn report(enabled: bool, log: &Path, log_exists: bool) -> String {
    let state = if enabled { "on" } else { "off" };
    let mut out = format!("Diagnostics: {state}\n");
    if enabled || log_exists {
        out.push_str(&format!("Local log (4 MiB max): {}\n", log.display()));
    }
    out
}

#[cfg(test)]
mod tests;
