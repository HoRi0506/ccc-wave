use super::super::child_lease::ccc_child_lease;
use std::fs::{self, DirBuilder, File, Permissions};
use std::os::fd::{AsRawFd, FromRawFd, RawFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{DirBuilderExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::Barrier;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant, UNIX_EPOCH};

pub(super) const CREATE: u8 = 1;
pub(super) const COUNT: u8 = 2;
pub(super) const PLANTED: &str = ".child-0123456789ab4def8123456789abcdef.lock";
// Both values are identical on macOS and Linux.
const F_GETFD: i32 = 1;
const FD_CLOEXEC: i32 = 1;

unsafe extern "C" {
    fn fcntl(fd: i32, command: i32, ...) -> i32;
}

pub(super) struct TempFolder(pub(super) PathBuf);

impl TempFolder {
    pub(super) fn new() -> Self {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        let nanos = UNIX_EPOCH.elapsed().unwrap().as_nanos();
        let serial = NEXT.fetch_add(1, Ordering::Relaxed);
        let name = format!("ccc-lease-{}-{nanos}-{serial}", std::process::id());
        let base = fs::canonicalize(std::env::temp_dir()).unwrap();
        let path = base.join(name);
        private_dir(&path);
        Self(path)
    }
}

impl Drop for TempFolder {
    fn drop(&mut self) {
        if let Err(error) = fs::remove_dir_all(&self.0) {
            eprintln!("cleanup of {} failed: {error}", self.0.display());
        }
    }
}

pub(super) fn private_dir(path: &Path) {
    DirBuilder::new().mode(0o700).create(path).unwrap();
}

pub(super) fn entries(path: &Path) -> usize {
    fs::read_dir(path).unwrap().map(Result::unwrap).count()
}

pub(super) fn write_mode(path: &Path, mode: u32) {
    fs::write(path, b"").unwrap();
    fs::set_permissions(path, Permissions::from_mode(mode)).unwrap();
}

pub(super) fn call_bytes(op: u8, path: &[u8]) -> i64 {
    let mut wire = vec![op];
    wire.extend_from_slice(path);
    let len = i64::try_from(wire.len()).unwrap();
    // SAFETY: the pointer and length describe one live buffer.
    unsafe { ccc_child_lease(wire.as_ptr(), len) }
}

pub(super) fn call(op: u8, folder: &Path) -> i64 {
    call_bytes(op, folder.as_os_str().as_bytes())
}

pub(super) fn create(folder: &Path) -> File {
    let fd = call(CREATE, folder);
    assert!(fd >= 0, "lease creation failed");
    // SAFETY: a successful create transfers ownership of a fresh descriptor.
    unsafe { File::from_raw_fd(RawFd::try_from(fd).unwrap()) }
}

/// Other tests may fork and briefly hold a copy of a closed descriptor until exec.
pub(super) fn await_released(folder: &Path, expected: i64) {
    let deadline = Instant::now() + Duration::from_secs(5);
    loop {
        let seen = call(COUNT, folder);
        if seen == expected {
            return;
        }
        assert!(seen > expected, "count {seen} is below {expected}");
        assert!(Instant::now() < deadline, "count stayed at {seen}");
        std::thread::sleep(Duration::from_millis(5));
    }
}

pub(super) fn probe_in_parallel(folder: &Path, expected: i64) {
    let barrier = Barrier::new(8);
    std::thread::scope(|scope| {
        for _ in 0..8 {
            scope.spawn(|| {
                barrier.wait();
                for _ in 0..50 {
                    assert_eq!(call(COUNT, folder), expected);
                }
            });
        }
    });
}

/// Created names are UUIDv4 even though the scanner accepts any lowercase hex.
pub(super) fn assert_lease_name(name: &str) {
    let hex = name.strip_prefix(".child-").unwrap();
    let hex = hex.strip_suffix(".lock").unwrap().as_bytes();
    let lower_hex = |byte: &u8| matches!(byte, b'0'..=b'9' | b'a'..=b'f');
    assert_eq!(hex.len(), 32);
    assert!(hex.iter().all(lower_hex));
    assert!(hex[12] == b'4' && b"89ab".contains(&hex[16]));
}

pub(super) fn assert_cloexec(lease: &File) {
    // SAFETY: F_GETFD only reads flags of a descriptor owned by `lease`.
    let flags = unsafe { fcntl(lease.as_raw_fd(), F_GETFD) };
    assert!(flags >= 0 && flags & FD_CLOEXEC != 0);
}
