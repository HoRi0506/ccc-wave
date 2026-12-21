//! Materializes a verified staged package into a caller-owned private directory.

use std::fs::{self, DirBuilder, File, Metadata, OpenOptions, Permissions};
use std::io::{self, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::Path;

#[cfg(test)]
#[path = "package_tests.rs"]
mod tests;

const PRIVATE_DIR: u32 = 0o700;
const PRIVATE_FILE: u32 = 0o600;
const MODE_BITS: u32 = 0o7777;
const HELPERS: [&str; 2] = ["manage.py", "diagnostics.py"];
const OWNER_MARKER: &str = ".ccc-owned";
const TARGET_DIR: &str = "target";
const SHARED_DIR: &str = "ccc-shared";

/// Verifies `stage` and copies its payload, helpers and ownership marker into `dest`.
pub(super) fn prepare(stage: &Path, dest: &Path) -> io::Result<()> {
    super::package_manifest::verify(stage)?;
    materialize(stage, dest, cfg!(target_os = "linux"))
}

fn materialize(stage: &Path, dest: &Path, linux_shared: bool) -> io::Result<()> {
    require_dir(dest)?;
    let payload = stage.join("payload");
    require_dir(&payload)?;
    let missing = if linux_shared {
        MissingShared::Create
    } else {
        MissingShared::Skip
    };
    copy_children(&payload, dest, Some(missing))?;
    if linux_shared {
        ensure_target(&dest.join(TARGET_DIR))?;
    }
    for name in HELPERS {
        copy_helper(&stage.join(name), &dest.join(name))?;
    }
    write_marker(&dest.join(OWNER_MARKER))?;
    set_mode(dest, PRIVATE_DIR)
}

/// What to do when the top-level target has no shared directory.
#[derive(Clone, Copy)]
enum MissingShared {
    Create,
    Skip,
}

/// Copies entries; `shared` is set only for the payload root, whose target holds the shared dir.
fn copy_children(src: &Path, dst: &Path, shared: Option<MissingShared>) -> io::Result<()> {
    let mut names = fs::read_dir(src)?
        .map(|entry| entry.map(|entry| entry.file_name()))
        .collect::<io::Result<Vec<_>>>()?;
    names.sort();
    for name in names {
        let (from, to) = (src.join(&name), dst.join(&name));
        let meta = fs::symlink_metadata(&from)?;
        if meta.is_dir() {
            let secure = shared.filter(|_| name.to_str() == Some(TARGET_DIR));
            copy_dir(&from, &to, &meta, secure)?;
        } else if meta.is_file() {
            copy_contents(&from, &meta, &to, meta.mode() & MODE_BITS)?;
        } else {
            return Err(rejected(&from));
        }
    }
    Ok(())
}

fn copy_dir(
    from: &Path,
    to: &Path,
    meta: &Metadata,
    shared: Option<MissingShared>,
) -> io::Result<()> {
    make_private_dir(to)?;
    copy_children(from, to, None)?;
    if let Some(missing) = shared {
        secure_shared_dir(to, missing)?;
    }
    set_mode(to, meta.mode() & MODE_BITS)
}

fn ensure_target(target: &Path) -> io::Result<()> {
    match fs::symlink_metadata(target) {
        Ok(meta) if meta.is_dir() => Ok(()),
        Ok(_) => Err(rejected(target)),
        Err(err) if err.kind() == io::ErrorKind::NotFound => {
            make_private_dir(target)?;
            secure_shared_dir(target, MissingShared::Create)
        }
        Err(err) => Err(err),
    }
}

fn secure_shared_dir(target: &Path, missing: MissingShared) -> io::Result<()> {
    let shared = target.join(SHARED_DIR);
    match fs::symlink_metadata(&shared) {
        Ok(meta) if meta.is_dir() => set_mode(&shared, PRIVATE_DIR),
        Ok(_) => Err(rejected(&shared)),
        Err(err) if err.kind() == io::ErrorKind::NotFound => match missing {
            MissingShared::Create => make_private_dir(&shared),
            MissingShared::Skip => Ok(()),
        },
        Err(err) => Err(err),
    }
}

fn copy_helper(from: &Path, to: &Path) -> io::Result<()> {
    let meta = fs::symlink_metadata(from)?;
    if !meta.is_file() {
        return Err(rejected(from));
    }
    copy_contents(from, &meta, to, PRIVATE_FILE)
}

fn copy_contents(from: &Path, meta: &Metadata, to: &Path, mode: u32) -> io::Result<()> {
    let mut source = open_regular(from, meta)?;
    let mut target = create_file(to)?;
    io::copy(&mut source, &mut target)?;
    target.set_permissions(Permissions::from_mode(mode))
}

fn open_regular(path: &Path, expected: &Metadata) -> io::Result<File> {
    let file = File::open(path)?;
    let opened = file.metadata()?;
    if !opened.is_file() || opened.dev() != expected.dev() || opened.ino() != expected.ino() {
        return Err(rejected(path));
    }
    Ok(file)
}

fn write_marker(path: &Path) -> io::Result<()> {
    let mut file = create_file(path)?;
    file.write_all(format!("ccc-wave {}", env!("CARGO_PKG_VERSION")).as_bytes())?;
    file.set_permissions(Permissions::from_mode(PRIVATE_FILE))
}

fn create_file(path: &Path) -> io::Result<File> {
    OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(PRIVATE_FILE)
        .open(path)
}

fn make_private_dir(path: &Path) -> io::Result<()> {
    DirBuilder::new().mode(PRIVATE_DIR).create(path)?;
    set_mode(path, PRIVATE_DIR)
}

fn set_mode(path: &Path, mode: u32) -> io::Result<()> {
    fs::set_permissions(path, Permissions::from_mode(mode))
}

fn require_dir(path: &Path) -> io::Result<()> {
    if fs::symlink_metadata(path)?.is_dir() {
        Ok(())
    } else {
        Err(rejected(path))
    }
}

fn rejected(path: &Path) -> io::Error {
    io::Error::new(
        io::ErrorKind::InvalidData,
        format!("unsupported package entry: {}", path.display()),
    )
}
