/// Initialize inotify or add a watch without taking ownership of any fd.
///
/// # Safety
/// A non-null pointer with a length in `1..=4096` must reference that many
/// initialized, readable bytes in one allocation, unchanged during this call.
pub unsafe fn watch(ptr: *const u8, byte_len: i64, fd: i64) -> i64 {
    if !(-1..=i64::from(i32::MAX)).contains(&fd)
        || !(0..=4096).contains(&byte_len)
        || (fd == -1 && byte_len != 0)
        || (fd >= 0 && byte_len == 0)
        || (byte_len > 0 && ptr.is_null())
    {
        return -1;
    }
    #[cfg(all(
        target_os = "linux",
        any(target_arch = "aarch64", target_arch = "x86_64")
    ))]
    {
        // SAFETY: Validation above and the caller's allocation permit the read.
        unsafe { linux::watch(ptr, byte_len as usize, fd as i32) }
    }
    #[cfg(not(all(
        target_os = "linux",
        any(target_arch = "aarch64", target_arch = "x86_64")
    )))]
    {
        -1
    }
}

#[cfg(all(
    target_os = "linux",
    any(target_arch = "aarch64", target_arch = "x86_64")
))]
mod linux {
    use std::ffi::{CString, c_char, c_int, c_uint};

    const FLAGS: c_int = 0x80000 | 0x800;
    const MASK: c_uint = 0x03000000 | 0x0fce;

    unsafe extern "C" {
        fn inotify_init1(flags: c_int) -> c_int;
        fn inotify_add_watch(fd: c_int, path: *const c_char, mask: c_uint) -> c_int;
    }

    fn errno() -> Option<i32> {
        std::io::Error::last_os_error().raw_os_error()
    }

    pub(super) fn syscall(
        operation: impl FnOnce() -> i32,
        errno: impl FnOnce() -> Option<i32>,
    ) -> i64 {
        let result = operation();
        if result >= 0 {
            return i64::from(result);
        }
        let code = errno().filter(|code| *code > 0).unwrap_or(5);
        -(i64::from(code) + 1)
    }

    pub(super) unsafe fn watch(ptr: *const u8, byte_len: usize, fd: i32) -> i64 {
        if fd == -1 {
            // SAFETY: The flags are valid on both supported Linux architectures.
            return syscall(|| unsafe { inotify_init1(FLAGS) }, errno);
        }
        // SAFETY: The caller guarantees a live allocation of byte_len bytes.
        let bytes = unsafe { std::slice::from_raw_parts(ptr, byte_len) };
        let Ok(path) = CString::new(bytes) else {
            return -1;
        };
        // SAFETY: CString owns a terminated copy for the duration of the call.
        syscall(
            || unsafe { inotify_add_watch(fd, path.as_ptr(), MASK) },
            errno,
        )
    }
}

#[cfg(test)]
mod tests {
    use super::watch;

    #[test]
    fn rejects_invalid_arguments_before_reading_or_calling_libc() {
        let bytes = [b'x'; 4096];
        let ptr = bytes.as_ptr();
        let cases = [
            (ptr, 1, i64::MIN),
            (ptr, 1, -2),
            (ptr, 1, i64::from(i32::MAX) + 1),
            (ptr, 1, i64::MAX),
            (ptr, i64::MIN, 0),
            (ptr, -1, 0),
            (ptr, 4097, 0),
            (ptr, i64::MAX, 0),
            (ptr, 1, -1),
            (ptr, 4096, -1),
            (ptr, 0, 0),
            (std::ptr::null(), 0, 0),
            (std::ptr::null(), 1, 0),
            (std::ptr::null(), 4096, 0),
            (std::ptr::null(), 1, -1),
        ];
        for (ptr, len, fd) in cases {
            // SAFETY: In-range non-null inputs have sufficient backing storage;
            // invalid lengths and null pointers must be rejected without reads.
            assert_eq!(unsafe { watch(ptr, len, fd) }, -1, "len={len}, fd={fd}");
        }
    }

    #[test]
    fn rejects_internal_nul_including_the_length_boundary() {
        for path in [&b"\0"[..], &b"x\0y"[..], &b"x\0"[..]] {
            // SAFETY: Each slice contains exactly the supplied initialized bytes.
            assert_eq!(unsafe { watch(path.as_ptr(), path.len() as i64, 0) }, -1);
        }
        let mut path = [b'x'; 4096];
        path[4095] = 0;
        // SAFETY: The array contains all 4096 initialized bytes.
        assert_eq!(unsafe { watch(path.as_ptr(), 4096, 0) }, -1);
    }

    #[cfg(not(all(
        target_os = "linux",
        any(target_arch = "aarch64", target_arch = "x86_64")
    )))]
    #[test]
    fn unsupported_platform_rejects_valid_requests() {
        // SAFETY: Initialization reads no memory; the add path is a live slice.
        unsafe {
            assert_eq!(watch(std::ptr::null(), 0, -1), -1);
            assert_eq!(watch(b"path".as_ptr(), 4, 0), -1);
        }
    }
}

#[cfg(all(
    test,
    target_os = "linux",
    any(target_arch = "aarch64", target_arch = "x86_64")
))]
mod linux_tests {
    use super::{linux, watch};
    use std::ffi::c_int;
    use std::os::fd::{FromRawFd, IntoRawFd, OwnedFd};
    use std::os::unix::ffi::OsStrExt;
    use std::path::Path;

    unsafe extern "C" {
        fn fcntl(fd: c_int, command: c_int, ...) -> c_int;
        fn close(fd: c_int) -> c_int;
    }

    #[test]
    fn failures_are_encoded_once_and_never_signal_fallback() {
        for (errno, expected) in [
            (Some(1), -2),
            (Some(5), -6),
            (None, -6),
            (Some(0), -6),
            (Some(-1), -6),
            (Some(i32::MIN), -6),
            (Some(i32::MAX), -(i64::from(i32::MAX) + 1)),
        ] {
            let mut calls = 0;
            let mut reads = 0;
            let result = linux::syscall(
                || {
                    calls += 1;
                    -1
                },
                || {
                    reads += 1;
                    errno
                },
            );
            assert_eq!(result, expected);
            assert_eq!((calls, reads), (1, 1));
            assert!(result < -1);
        }
        for value in [0, 7, i32::MAX] {
            let mut calls = 0;
            assert_eq!(
                linux::syscall(
                    || {
                        calls += 1;
                        value
                    },
                    || panic!("successful calls must not inspect errno"),
                ),
                i64::from(value)
            );
            assert_eq!(calls, 1);
        }
    }

    fn add(path: &Path, fd: i64) -> i64 {
        let bytes = path.as_os_str().as_bytes();
        // SAFETY: The path bytes remain live and unchanged for the entire call.
        unsafe { watch(bytes.as_ptr(), bytes.len() as i64, fd) }
    }

    #[test]
    fn real_init_add_flags_errors_and_caller_close() {
        let nonce = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let path = std::env::temp_dir().join(format!("ccc-inotify-{}-{nonce}", std::process::id()));
        std::fs::create_dir(&path).unwrap();
        // SAFETY: Initialization does not read the pointer.
        let fd = unsafe { watch(std::ptr::null(), 0, -1) };
        assert!(fd >= 0, "init returned {fd}");
        // SAFETY: The successful init returned a fresh, exclusively owned fd.
        let owned = unsafe { OwnedFd::from_raw_fd(fd as i32) };
        // SAFETY: These fcntl commands take no third argument and borrow the fd.
        unsafe {
            assert_eq!(fcntl(fd as i32, 1) & 1, 1);
            assert_eq!(fcntl(fd as i32, 3) & 0x800, 0x800);
        }
        assert!(add(&path, fd) >= 0);
        assert_eq!(add(&path.join("missing"), fd), -3);
        assert_eq!(add(&path, i64::from(i32::MAX)), -10);
        let file = path.join("file");
        std::fs::write(&file, b"").unwrap();
        assert_eq!(add(&file, fd), -21);
        let link = path.join("link");
        std::os::unix::fs::symlink(&path, &link).unwrap();
        assert_eq!(add(&link, fd), -21);
        // SAFETY: into_raw_fd transfers sole ownership to this explicit close.
        assert_eq!(unsafe { close(owned.into_raw_fd()) }, 0);
        std::fs::remove_file(link).unwrap();
        std::fs::remove_file(file).unwrap();
        std::fs::remove_dir(path).unwrap();
    }
}
