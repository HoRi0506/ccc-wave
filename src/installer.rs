use std::env;
use std::ffi::OsString;
use std::fs;
use std::io::{self, Read};
use std::os::unix::ffi::OsStringExt;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

const PREPARE: &str = r#"
import os
import sys
from pathlib import Path
os.umask(0o077)
sys.path.insert(0, sys.argv[1])
import manage as m
m.build(Path(sys.argv[2]))
m.viewer()
"#;

const FINISH: &str = r#"
import os
import sys
os.umask(0o077)
sys.path.insert(0, sys.argv[1])
import manage as m
m.retire_helper()
other = m.HOME / '.codex/skills/ccc/SKILL.md'
if other.is_file() and other.resolve() != (m.SKILLS / 'ccc/SKILL.md').resolve():
    print('Another CCC skill is present. Select CCC Wave. No other skills removed.')
m.configure(sys.argv[2] or None)
print('Ready. Restart Codex, use $ccc for research or $csetup in a project.')
"#;

pub fn run(stage: &Path, args: &[String], quiet: bool) -> io::Result<bool> {
    let value = logging(args)?;
    let home = env::var_os("HOME")
        .map(PathBuf::from)
        .filter(|path| path.is_absolute())
        .ok_or_else(|| io::Error::other("HOME must be absolute"))?;
    if !Command::new("/usr/bin/python3")
        .args([
            "-I",
            "-B",
            "-c",
            "import sys; sys.exit(sys.version_info < ((3,10) if sys.platform == 'linux' else (3,9)))",
        ])
        .status()?
        .success()
    {
        return Err(io::Error::other("Unsupported /usr/bin/python3 version"));
    }
    let guard = super::install_guard::acquire(&home)?;
    let retired = guard
        .previous
        .as_deref()
        .map(fs::symlink_metadata)
        .transpose()?
        .map(|meta| (meta.dev(), meta.ino()));
    let (dest, id) = fresh_build(&guard.root)?;
    let prepared = adapter(stage, PREPARE, quiet)
        .arg(&dest)
        .status()
        .map(|s| s.success());
    if !matches!(&prepared, Ok(true)) {
        remove_unreferenced(&guard.root, &dest, id);
        return prepared;
    }
    if let Err(error) = super::activate::publish(
        &guard.root,
        &guard.skills,
        guard.current.as_deref(),
        guard.previous.as_deref(),
        &dest,
    ) {
        remove_unreferenced(&guard.root, &dest, id);
        return Err(error);
    }
    if guard.current.is_some() {
        let mut upgrade = Command::new("/usr/bin/python3");
        upgrade
            .args(["-EsB"])
            .arg(dest.join("scripts/wave/viewer_upgrade.py"));
        if quiet {
            upgrade.stdout(Stdio::null());
        }
        let _ = upgrade.status();
    }
    if let (Some(previous), Some(id)) = (guard.previous.as_deref(), retired)
        && guard.current.as_deref() != Some(previous)
        && owned_marker(previous)
    {
        remove_unreferenced(&guard.root, previous, id);
    }
    let default = if guard.current.is_some() { "" } else { "off" };
    let status = adapter(stage, FINISH, quiet)
        .arg(value.unwrap_or(default))
        .status()?;
    Ok(status.success())
}

fn logging(args: &[String]) -> io::Result<Option<&str>> {
    match args {
        [] => Ok(None),
        [flag, value] if flag == "--logging" && matches!(value.as_str(), "on" | "off") => {
            Ok(Some(value.as_str()))
        }
        _ => Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "Expected no arguments or --logging on/off",
        )),
    }
}

fn adapter(stage: &Path, script: &str, quiet: bool) -> Command {
    let mut cmd = Command::new("/usr/bin/python3");
    cmd.args(["-I", "-B", "-c", script]).arg(stage);
    if quiet {
        cmd.stdout(Stdio::null());
    }
    cmd
}

fn fresh_build(root: &Path) -> io::Result<(PathBuf, (u64, u64))> {
    let output = Command::new("/usr/bin/mktemp")
        .env_clear()
        .arg("-d")
        .arg(root.join("build-XXXXXXXX"))
        .output()?;
    if !output.status.success() {
        return Err(io::Error::other("Cannot create private runtime build"));
    }
    let mut bytes = output.stdout;
    if bytes.pop() != Some(b'\n') {
        return Err(io::Error::other("Invalid build directory response"));
    }
    let dest = PathBuf::from(OsString::from_vec(bytes));
    let id =
        build_identity(root, &dest).ok_or_else(|| io::Error::other("Invalid build directory"))?;
    Ok((dest, id))
}

fn build_identity(root: &Path, path: &Path) -> Option<(u64, u64)> {
    if path.parent()? != root
        || !path.file_name()?.to_str()?.starts_with("build-")
        || fs::canonicalize(path).ok()?.as_path() != path
    {
        return None;
    }
    let metadata = fs::symlink_metadata(path).ok()?;
    metadata
        .is_dir()
        .then_some((metadata.dev(), metadata.ino()))
}

fn live_target(root: &Path, name: &str) -> io::Result<Option<PathBuf>> {
    let link = root.join(name);
    match fs::read_link(&link) {
        Ok(target) if build_identity(root, &target).is_some() => Ok(Some(target)),
        Ok(_) => Err(io::Error::other("Invalid live build target")),
        Err(error) if error.kind() == io::ErrorKind::NotFound => {
            match fs::symlink_metadata(&link) {
                Err(missing) if missing.kind() == io::ErrorKind::NotFound => Ok(None),
                _ => Err(error),
            }
        }
        Err(error) => Err(error),
    }
}

fn remove_unreferenced(root: &Path, build: &Path, id: (u64, u64)) {
    let (Ok(current), Ok(previous)) = (live_target(root, "current"), live_target(root, "previous"))
    else {
        return;
    };
    if current.as_deref() == Some(build) || previous.as_deref() == Some(build) {
        return;
    }
    if build_identity(root, build) == Some(id) {
        let _ = fs::remove_dir_all(build);
    }
}

/// Accept a regular, single-link marker of at most 128 bytes containing exactly
/// `ccc-wave X.Y.Z` with ASCII numeric components, regardless of version.
/// The caller retains the lease and checks directory identity before pruning.
fn owned_marker(path: &Path) -> bool {
    const LIMIT: u64 = 128;
    let marker = path.join(".ccc-owned");
    let Ok(metadata) = fs::symlink_metadata(&marker) else {
        return false;
    };
    if !metadata.is_file() || metadata.nlink() != 1 || metadata.len() > LIMIT {
        return false;
    }
    let Ok(file) = fs::File::open(&marker) else {
        return false;
    };
    let Ok(opened) = file.metadata() else {
        return false;
    };
    if !opened.is_file()
        || opened.nlink() != 1
        || (opened.dev(), opened.ino(), opened.len())
            != (metadata.dev(), metadata.ino(), metadata.len())
    {
        return false;
    }
    let mut bytes = Vec::new();
    if file.take(LIMIT + 1).read_to_end(&mut bytes).is_err() || bytes.len() as u64 != metadata.len()
    {
        return false;
    }
    let Some(version) = bytes.strip_prefix(b"ccc-wave ") else {
        return false;
    };
    let mut components = version.split(|byte| *byte == b'.');
    (0..3).all(|_| {
        components.next().is_some_and(|component| {
            !component.is_empty() && component.iter().all(u8::is_ascii_digit)
        })
    }) && components.next().is_none()
}

#[cfg(test)]
#[path = "installer_tests.rs"]
mod tests;
