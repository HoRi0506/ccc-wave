/// Creates an exclusively locked lease (op 1), or counts exclusive locks (op 2).
/// Returns an owned descriptor for creation, a count for scanning, or -1.
///
/// # Safety
/// For a nonnull pointer and a length in 2..=4097, `data` must reference that
/// many readable, initialized bytes in one allocation, unchanged during this
/// call. The caller must supply a trusted private run directory and keep its
/// path and directory identity stable throughout the call, including ancestors.
/// The caller owns a returned descriptor and must close it, retaining it
/// through any child handoff.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_child_lease(data: *const u8, n: i64) -> i64 {
    if data.is_null() || !(2..=4097).contains(&n) {
        return -1;
    }
    let len = n as usize;
    if (data as usize).checked_add(len).is_none() {
        return -1;
    }
    // SAFETY: readability and allocation provenance are the caller's contract;
    // the length and address arithmetic have been checked above.
    let bytes = unsafe { std::slice::from_raw_parts(data, len) };
    if !matches!(bytes[0], 1 | 2) || bytes[1] != b'/' || bytes[1..].contains(&0) {
        return -1;
    }
    #[cfg(any(target_os = "linux", target_os = "macos"))]
    {
        implementation::run(bytes[0], &bytes[1..]).unwrap_or(-1)
    }
    #[cfg(not(any(target_os = "linux", target_os = "macos")))]
    {
        -1
    }
}

#[cfg(any(target_os = "linux", target_os = "macos"))]
mod implementation {
    use std::ffi::{CStr, CString, OsStr, c_char, c_int, c_uint};
    use std::fs::{File, OpenOptions, Permissions, TryLockError};
    use std::io::{self, Read};
    use std::os::fd::{AsRawFd, FromRawFd, IntoRawFd};
    use std::os::unix::ffi::OsStrExt;
    use std::os::unix::fs::{MetadataExt, OpenOptionsExt, PermissionsExt};
    use std::path::{Component, Path, PathBuf};

    // CLOEXEC, DIRECTORY, NOFOLLOW, NONBLOCK, CREAT, EXCL, in that order.
    #[cfg(target_os = "macos")]
    const FLAGS: [c_int; 6] = [0x1000000, 0x100000, 0x100, 0x4, 0x200, 0x800];
    #[cfg(all(
        target_os = "linux",
        any(
            target_arch = "x86",
            target_arch = "x86_64",
            target_arch = "riscv32",
            target_arch = "riscv64"
        )
    ))]
    const FLAGS: [c_int; 6] = [0x80000, 0x10000, 0x20000, 0x800, 0x40, 0x80];
    #[cfg(all(target_os = "linux", any(target_arch = "arm", target_arch = "aarch64")))]
    const FLAGS: [c_int; 6] = [0x80000, 0x4000, 0x8000, 0x800, 0x40, 0x80];
    #[cfg(all(
        target_os = "linux",
        not(any(
            target_arch = "x86",
            target_arch = "x86_64",
            target_arch = "riscv32",
            target_arch = "riscv64",
            target_arch = "arm",
            target_arch = "aarch64"
        ))
    ))]
    const FLAGS: [c_int; 6] = [0; 6];

    unsafe extern "C" {
        fn openat(dirfd: c_int, path: *const c_char, flags: c_int, ...) -> c_int;
        fn geteuid() -> c_uint;
    }

    fn invalid() -> io::Error {
        io::Error::new(io::ErrorKind::InvalidInput, "invalid child lease object")
    }

    pub(super) fn run(op: u8, raw_path: &[u8]) -> io::Result<i64> {
        if FLAGS[0] == 0 {
            return Err(io::Error::new(
                io::ErrorKind::Unsupported,
                "unsupported Linux architecture",
            ));
        }
        let supplied = Path::new(OsStr::from_bytes(raw_path));
        if supplied
            .components()
            .any(|part| part == Component::ParentDir)
        {
            return Err(invalid());
        }
        // Remove trailing slashes and dot components before NOFOLLOW, so a
        // final symlink cannot be disguised as `link/` or `link/.`.
        let path: PathBuf = supplied.components().collect();
        let [cloexec, directory, nofollow, _, _, _] = FLAGS;
        let folder = OpenOptions::new()
            .read(true)
            .custom_flags(cloexec | directory | nofollow)
            .open(&path)?;
        // SAFETY: geteuid takes no arguments and has no memory preconditions.
        let uid = unsafe { geteuid() };
        validate_folder(&folder, &path, uid)?;
        match op {
            1 => create(&folder, &path, uid),
            2 => count(&folder, &path, uid),
            _ => Err(invalid()),
        }
    }

    fn open_at(folder: &File, name: &CStr, flags: c_int) -> io::Result<File> {
        // SAFETY: folder owns a live descriptor, name is NUL terminated, and
        // the promoted mode argument is supplied for calls using O_CREAT.
        let fd = unsafe { openat(folder.as_raw_fd(), name.as_ptr(), flags, 0o600 as c_uint) };
        if fd < 0 {
            return Err(io::Error::last_os_error());
        }
        // SAFETY: successful openat returns a new descriptor owned by this call.
        Ok(unsafe { File::from_raw_fd(fd) })
    }

    fn validate_folder(folder: &File, path: &Path, uid: u32) -> io::Result<()> {
        let pinned = folder.metadata()?;
        let named = std::fs::symlink_metadata(path)?;
        if !pinned.is_dir()
            || pinned.uid() != uid
            || pinned.mode() & 0o077 != 0
            || !named.is_dir()
            || named.dev() != pinned.dev()
            || named.ino() != pinned.ino()
            || named.uid() != uid
            || named.mode() & 0o077 != 0
        {
            return Err(invalid());
        }
        Ok(())
    }

    fn validate_file(file: &File, uid: u32) -> io::Result<()> {
        let metadata = file.metadata()?;
        if !metadata.is_file()
            || metadata.nlink() != 1
            || metadata.uid() != uid
            || metadata.mode() & 0o077 != 0
        {
            return Err(invalid());
        }
        Ok(())
    }

    fn create(folder: &File, path: &Path, uid: u32) -> io::Result<i64> {
        let mut random = [0_u8; 16];
        File::open("/dev/urandom")?.read_exact(&mut random)?;
        random[6] = (random[6] & 0x0f) | 0x40;
        random[8] = (random[8] & 0x3f) | 0x80;
        let mut name = *b".child-00000000000000000000000000000000.lock";
        let hex = b"0123456789abcdef";
        for (index, byte) in random.into_iter().enumerate() {
            name[7 + index * 2] = hex[usize::from(byte >> 4)];
            name[8 + index * 2] = hex[usize::from(byte & 0x0f)];
        }
        let name = CString::new(name).map_err(|_| invalid())?;
        let [cloexec, _, nofollow, _, create, excl] = FLAGS;
        // O_RDWR is 2 on every supported target; O_CREAT | O_EXCL supplies
        // create_new semantics. A collision is a failure, without retrying.
        let file = open_at(folder, &name, 2 | cloexec | nofollow | create | excl)?;
        file.set_permissions(Permissions::from_mode(0o600))?;
        validate_file(&file, uid)?;
        file.lock()?;
        validate_file(&file, uid)?;
        validate_folder(folder, path, uid)?;
        // Never explicitly unlock: inherited descriptors share this lock.
        Ok(i64::from(file.into_raw_fd()))
    }

    fn exact_name(name: &[u8]) -> bool {
        name.len() == 44
            && name.starts_with(b".child-")
            && name.ends_with(b".lock")
            && name[7..39]
                .iter()
                .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(byte))
    }

    fn count(folder: &File, path: &Path, uid: u32) -> io::Result<i64> {
        // Enumeration uses the stable pathname; probes use the pinned directory.
        // Identity checks detect replacement, but the caller must prevent ABA.
        validate_folder(folder, path, uid)?;
        let entries = std::fs::read_dir(path)?;
        validate_folder(folder, path, uid)?;
        let [cloexec, _, nofollow, nonblock, _, _] = FLAGS;
        let mut locked = 0_i64;
        for entry in entries {
            let name = entry?.file_name();
            if !exact_name(name.as_bytes()) {
                continue;
            }
            let name = CString::new(name.as_bytes()).map_err(|_| invalid())?;
            // O_RDONLY is zero. NONBLOCK avoids hanging on a substituted FIFO.
            let file = open_at(folder, &name, cloexec | nofollow | nonblock)?;
            validate_file(&file, uid)?;
            match file.try_lock_shared() {
                Ok(()) => {}
                Err(TryLockError::WouldBlock) => {
                    locked = locked.checked_add(1).ok_or_else(invalid)?;
                }
                Err(TryLockError::Error(error)) => return Err(error),
            }
            // Closing releases a successful probe; no explicit unlock call.
        }
        validate_folder(folder, path, uid)?;
        Ok(locked)
    }
}
