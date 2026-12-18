//! Native viewer upgrade decisions; live handoffs and uncertain states use the Python helper.
use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

const SERVER: &str = "target/ccc-shared/ccc_dashboard";
const LIMIT: u64 = 4096;
const CHUNK: u64 = 8192;

#[derive(Debug, PartialEq, Eq)]
enum Decision {
    Offline,
    Unchanged,
    Helper,
}

pub(super) fn upgrade(dest: &Path, quiet: bool) {
    let base = dest.parent().and_then(Path::parent);
    let decision = decide(
        cfg!(target_os = "linux"),
        base.is_some_and(crate::doctor::viewer_live),
        || base.is_some_and(|base| endpoint_absent(base, Path::new(super::SOCKET_ROOT))),
        || unchanged_server(dest),
    );
    match decision {
        Decision::Unchanged if !quiet => {
            let _ = writeln!(io::stdout(), "Dashboard: unchanged");
        }
        Decision::Helper => helper(dest, quiet),
        _ => {}
    }
}

/// Pure policy: offline needs an absent endpoint; Linux live states always hand off.
fn decide(
    linux: bool,
    live: bool,
    endpoint_absent: impl Fn() -> bool,
    identical: impl Fn() -> bool,
) -> Decision {
    match (live, linux) {
        (false, _) if endpoint_absent() => Decision::Offline,
        (true, false) if identical() => Decision::Unchanged,
        _ => Decision::Helper,
    }
}

fn helper(dest: &Path, quiet: bool) {
    let script = dest.join("scripts/wave/viewer_upgrade.py");
    let mut command = Command::new("/usr/bin/python3");
    command.args(["-EsB"]).arg(script);
    if quiet {
        command.stdout(Stdio::null());
    }
    let _ = command.status();
}

fn endpoint_absent(base: &Path, socket_root: &Path) -> bool {
    endpoint(&base.join("dashboard/viewer"), socket_root).is_some_and(|path| {
        fs::symlink_metadata(path).is_err_and(|error| error.kind() == io::ErrorKind::NotFound)
    })
}

/// Independent parser for `<line>\nCCC_LIVE_SOCKET=<root>/ccc-live-<8>/events\n`.
fn endpoint(viewer: &Path, socket_root: &Path) -> Option<PathBuf> {
    let text = String::from_utf8(read_small(viewer)?).ok()?;
    let (_, second) = text.strip_suffix('\n')?.split_once('\n')?;
    let value = second.strip_prefix("CCC_LIVE_SOCKET=")?;
    let suffix = value
        .strip_prefix(socket_root.to_str()?)?
        .strip_prefix("/ccc-live-")?
        .strip_suffix("/events")?;
    let valid = suffix.len() == 8 && suffix.bytes().all(suffix_byte);
    valid.then(|| PathBuf::from(value))
}

fn suffix_byte(byte: u8) -> bool {
    byte.is_ascii_lowercase() || byte.is_ascii_digit() || byte == b'_'
}

fn read_small(path: &Path) -> Option<Vec<u8>> {
    let (file, len) = open_regular(path)?;
    let mut bytes = Vec::new();
    file.take(LIMIT).read_to_end(&mut bytes).ok()?;
    (len <= LIMIT && bytes.len() as u64 == len).then_some(bytes)
}

fn open_regular(path: &Path) -> Option<(File, u64)> {
    let link = fs::symlink_metadata(path)
        .ok()
        .filter(fs::Metadata::is_file)?;
    let file = File::open(path).ok()?;
    let meta = file.metadata().ok()?;
    let same = meta.is_file() && (meta.dev(), meta.ino()) == (link.dev(), link.ino());
    same.then_some((file, meta.len()))
}

fn previous_build(dest: &Path) -> Option<PathBuf> {
    let parent = dest.parent()?;
    let previous = fs::canonicalize(parent.join("previous")).ok()?;
    let sibling = previous.parent() == Some(parent)
        && previous != dest
        && previous.file_name()?.to_str()?.starts_with("build-");
    sibling.then_some(previous)
}

fn unchanged_server(dest: &Path) -> bool {
    previous_build(dest)
        .is_some_and(|previous| same_bytes(&previous.join(SERVER), &dest.join(SERVER)))
}

fn same_bytes(left: &Path, right: &Path) -> bool {
    match (open_regular(left), open_regular(right)) {
        (Some((mut a, len)), Some((mut b, other))) if len == other => {
            same_stream(&mut a, &mut b, len)
        }
        _ => false,
    }
}

/// Compares at most `len` bytes per side in bounded chunks; short reads are refilled.
fn same_stream(a: &mut impl Read, b: &mut impl Read, len: u64) -> bool {
    let (mut x, mut y, mut total) = (Vec::new(), Vec::new(), 0);
    loop {
        x.clear();
        y.clear();
        let left = a.by_ref().take(CHUNK).read_to_end(&mut x);
        let right = b.by_ref().take(CHUNK).read_to_end(&mut y);
        total += x.len() as u64;
        if left.is_err() || right.is_err() || x != y || total > len {
            return false;
        }
        if (x.len() as u64) < CHUNK {
            return total == len;
        }
    }
}

#[cfg(test)]
#[path = "viewer_update_tests.rs"]
mod tests;
