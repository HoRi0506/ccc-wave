//! Shared, non-blocking build lease mirroring the Python `build_lease`.
//!
//! The lease is a shared `flock` on `<build>/.ccc-owned`. The marker is never
//! created or modified here. It is validated before and after locking so that
//! a replaced or linked marker is rejected.

use std::fs::{self, File, Metadata, OpenOptions, TryLockError};
use std::io;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

const MARKER: &str = ".ccc-owned";
const CONTENTION: &str = "CCC is replacing this build. Retry from the current installation.";

#[cfg(all(target_os = "linux", target_arch = "aarch64"))]
const O_NOFOLLOW: i32 = 0o100000;
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
const O_NOFOLLOW: i32 = 0o400000;
#[cfg(target_os = "macos")]
const O_NOFOLLOW: i32 = 0x100;

#[cfg(target_os = "linux")]
const O_NONBLOCK: i32 = 0o4000;
#[cfg(target_os = "macos")]
const O_NONBLOCK: i32 = 4;

unsafe extern "C" {
    fn geteuid() -> u32;
}

fn effective_uid() -> u32 {
    // SAFETY: POSIX geteuid takes no arguments, always succeeds and only
    // reads process credentials; it touches no Rust-managed memory.
    unsafe { geteuid() }
}

/// Takes a shared lease on the build that owns `root/scripts/ccc_preview.py`.
///
/// Never waits. The returned file holds the lock until it is dropped.
pub(super) fn acquire(root: &Path) -> io::Result<File> {
    let marker = marker_path(root)?;
    let euid = effective_uid();
    let file = open_marker(&marker)?;
    let opened = file.metadata()?;
    check_marker(&opened, euid)?;
    lock_shared(&file)?;
    let current = fs::symlink_metadata(&marker)?;
    check_marker(&current, euid)?;
    if current.dev() != opened.dev() || current.ino() != opened.ino() {
        return Err(unsafe_marker("was replaced while locking"));
    }
    Ok(file)
}

fn marker_path(root: &Path) -> io::Result<PathBuf> {
    let script = fs::canonicalize(root.join("scripts").join("ccc_preview.py"))?;
    let build = script.parent().and_then(Path::parent).ok_or_else(|| {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            "ccc_preview.py has no build directory",
        )
    })?;
    Ok(build.join(MARKER))
}

fn open_marker(marker: &Path) -> io::Result<File> {
    OpenOptions::new()
        .read(true)
        .custom_flags(O_NOFOLLOW | O_NONBLOCK)
        .open(marker)
}

fn check_marker(meta: &Metadata, euid: u32) -> io::Result<()> {
    if !meta.file_type().is_file() {
        return Err(unsafe_marker("is not a regular file"));
    }
    if meta.uid() != euid {
        return Err(unsafe_marker("is not owned by the effective user"));
    }
    if meta.nlink() != 1 {
        return Err(unsafe_marker("has more than one link"));
    }
    Ok(())
}

fn lock_shared(file: &File) -> io::Result<()> {
    match file.try_lock_shared() {
        Ok(()) => Ok(()),
        Err(TryLockError::WouldBlock) => Err(io::Error::new(io::ErrorKind::WouldBlock, CONTENTION)),
        Err(other) => Err(other.into()),
    }
}

fn unsafe_marker(reason: &str) -> io::Error {
    io::Error::new(
        io::ErrorKind::InvalidData,
        format!("build marker {MARKER} {reason}"),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::time::{SystemTime, UNIX_EPOCH};

    struct Fixture {
        root: PathBuf,
    }

    impl Fixture {
        fn bare(tag: &str) -> Self {
            static NEXT: AtomicUsize = AtomicUsize::new(0);
            let n = NEXT.fetch_add(1, Ordering::Relaxed);
            let nanos = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map_or(0, |d| d.as_nanos());
            let name = format!("ccc-build-guard-{}-{nanos}-{n}-{tag}", std::process::id());
            let root = std::env::temp_dir().join(name);
            fs::create_dir(&root).unwrap();
            fs::create_dir(root.join("scripts")).unwrap();
            Fixture { root }
        }

        fn with_script(tag: &str) -> Self {
            let fixture = Self::bare(tag);
            fs::write(fixture.root.join("scripts").join("ccc_preview.py"), "").unwrap();
            fixture
        }

        fn with_marker(tag: &str) -> Self {
            let fixture = Self::with_script(tag);
            fs::write(fixture.marker(), "").unwrap();
            fixture
        }

        fn marker(&self) -> PathBuf {
            self.root.join(MARKER)
        }
    }

    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.root);
        }
    }

    fn exclusive_would_block(marker: &Path) -> bool {
        let other = File::open(marker).unwrap();
        matches!(other.try_lock(), Err(TryLockError::WouldBlock))
    }

    #[test]
    fn regular_marker_is_held_shared_until_drop() {
        let fixture = Fixture::with_marker("regular");
        let held = acquire(&fixture.root).unwrap();
        let second = acquire(&fixture.root).unwrap();
        assert!(exclusive_would_block(&fixture.marker()));
        drop(held);
        drop(second);
        assert!(!exclusive_would_block(&fixture.marker()));
    }

    #[test]
    fn contention_fails_without_waiting() {
        let fixture = Fixture::with_marker("contention");
        let owner = File::open(fixture.marker()).unwrap();
        owner.try_lock().unwrap();
        let err = acquire(&fixture.root).unwrap_err();
        assert_eq!(err.kind(), io::ErrorKind::WouldBlock);
        assert_eq!(err.to_string(), CONTENTION);
    }

    #[test]
    fn symlinked_marker_is_rejected() {
        let fixture = Fixture::with_script("link");
        let target = fixture.root.join("target");
        fs::write(&target, "").unwrap();
        symlink(&target, fixture.marker()).unwrap();
        assert!(acquire(&fixture.root).is_err());
    }

    #[test]
    fn dangling_marker_link_is_rejected_and_not_created() {
        let fixture = Fixture::with_script("dangling");
        let target = fixture.root.join("absent");
        symlink(&target, fixture.marker()).unwrap();
        assert!(acquire(&fixture.root).is_err());
        assert!(fs::symlink_metadata(&target).is_err());
    }

    #[test]
    fn hard_linked_marker_is_rejected() {
        let fixture = Fixture::with_marker("hardlink");
        fs::hard_link(fixture.marker(), fixture.root.join("twin")).unwrap();
        let err = acquire(&fixture.root).unwrap_err();
        assert_eq!(err.kind(), io::ErrorKind::InvalidData);
    }

    #[test]
    fn directory_marker_is_rejected() {
        let fixture = Fixture::with_script("directory");
        fs::create_dir(fixture.marker()).unwrap();
        assert!(acquire(&fixture.root).is_err());
    }

    #[test]
    fn missing_marker_is_not_created() {
        let fixture = Fixture::with_script("missing");
        let err = acquire(&fixture.root).unwrap_err();
        assert_eq!(err.kind(), io::ErrorKind::NotFound);
        assert!(fs::symlink_metadata(fixture.marker()).is_err());
    }

    #[test]
    fn missing_script_is_rejected() {
        let fixture = Fixture::bare("noscript");
        fs::write(fixture.marker(), "").unwrap();
        let err = acquire(&fixture.root).unwrap_err();
        assert_eq!(err.kind(), io::ErrorKind::NotFound);
    }
}
