use std::ffi::{CString, c_char};
use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};

#[path = "viewer_update.rs"]
mod viewer_update;

#[cfg(target_os = "macos")]
const SOCKET_ROOT: &str = "/private/tmp";
#[cfg(target_os = "linux")]
const SOCKET_ROOT: &str = "/tmp";

unsafe extern "C" {
    fn getuid() -> u32;
    #[cfg(target_os = "macos")]
    fn renamex_np(old: *const c_char, new: *const c_char, flags: u32) -> i32;
    #[cfg(target_os = "linux")]
    fn renameat2(
        olddirfd: i32,
        old: *const c_char,
        newdirfd: i32,
        new: *const c_char,
        flags: u32,
    ) -> i32;
}

pub(super) fn initialize(base: &Path) -> io::Result<()> {
    initialize_with(base, Path::new(SOCKET_ROOT))
}

pub(super) fn upgrade(dest: &Path, quiet: bool) {
    viewer_update::upgrade(dest, quiet);
}

fn initialize_with(base: &Path, socket_root: &Path) -> io::Result<()> {
    let destination = base.join("dashboard");
    match fs::symlink_metadata(&destination) {
        Ok(_) => return validate_existing(&destination),
        Err(error) if error.kind() == io::ErrorKind::NotFound => {}
        Err(error) => return Err(error),
    }
    let temporary = Temporary::new(base, ".ccc-dashboard-")?;
    let stage = temporary.path.join("dashboard");
    private_directory(&stage)?;
    let mut secret = [0u8; 32];
    File::open("/dev/urandom")?.read_exact(&mut secret)?;
    let key: String = secret.iter().map(|byte| format!("{byte:02x}")).collect();
    let folder = Temporary::new(socket_root, "ccc-live-")?.release()?;
    let endpoint = folder.join("events");
    let endpoint = endpoint
        .to_str()
        .ok_or_else(|| io::Error::other("Invalid socket path encoding"))?;
    let viewer = format!(
        "CCC · 읽기 전용 · 브라우저에서 열기 http://127.0.0.1:49364/#{key}\nCCC_LIVE_SOCKET={endpoint}\n"
    );
    write_private(&stage.join("key"), key.as_bytes())?;
    write_private(&stage.join("viewer"), viewer.as_bytes())?;
    rename_exclusive(&stage, &destination)
}

fn validate_existing(directory: &Path) -> io::Result<()> {
    // SAFETY: getuid has no arguments or memory access requirements.
    let uid = unsafe { getuid() };
    let valid = fs::symlink_metadata(directory).is_ok_and(|metadata| {
        metadata.is_dir() && metadata.uid() == uid && metadata.mode() & 0o7777 == 0o700
    }) && fs::canonicalize(directory).is_ok_and(|canonical| canonical == directory)
        && ["key", "viewer"].iter().all(|name| {
            fs::symlink_metadata(directory.join(name)).is_ok_and(|metadata| metadata.is_file())
        });
    if valid {
        Ok(())
    } else {
        Err(io::Error::other("Existing dashboard incomplete"))
    }
}

fn private_directory(path: &Path) -> io::Result<()> {
    DirBuilder::new().mode(0o700).create(path)?;
    fs::set_permissions(path, fs::Permissions::from_mode(0o700))
}

fn write_private(path: &Path, bytes: &[u8]) -> io::Result<()> {
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(path)?;
    file.set_permissions(fs::Permissions::from_mode(0o600))?;
    file.write_all(bytes)
}

fn random_suffix() -> io::Result<String> {
    const ALPHABET: &[u8] = b"abcdefghijklmnopqrstuvwxyz0123456789";
    let mut random = File::open("/dev/urandom")?;
    let mut suffix = String::with_capacity(8);
    while suffix.len() < 8 {
        let mut byte = [0u8];
        random.read_exact(&mut byte)?;
        if byte[0] < 252 {
            suffix.push(ALPHABET[(byte[0] % 36) as usize] as char);
        }
    }
    Ok(suffix)
}

fn rename_exclusive(old: &Path, new: &Path) -> io::Result<()> {
    let old = CString::new(old.as_os_str().as_bytes())
        .map_err(|error| io::Error::new(io::ErrorKind::InvalidInput, error))?;
    let new = CString::new(new.as_os_str().as_bytes())
        .map_err(|error| io::Error::new(io::ErrorKind::InvalidInput, error))?;
    #[cfg(target_os = "macos")]
    // SAFETY: both pointers refer to live NUL-terminated strings; 4 is RENAME_EXCL.
    let result = unsafe { renamex_np(old.as_ptr(), new.as_ptr(), 4) };
    #[cfg(target_os = "linux")]
    // SAFETY: valid C strings; -100 is AT_FDCWD and 1 is RENAME_NOREPLACE.
    let result = unsafe { renameat2(-100, old.as_ptr(), -100, new.as_ptr(), 1) };
    if result == 0 {
        Ok(())
    } else {
        Err(io::Error::last_os_error())
    }
}

struct Temporary {
    path: PathBuf,
    identity: (u64, u64),
    active: bool,
}

impl Temporary {
    fn new(parent: &Path, prefix: &str) -> io::Result<Self> {
        for _ in 0..128 {
            let path = parent.join(format!("{prefix}{}", random_suffix()?));
            match DirBuilder::new().mode(0o700).create(&path) {
                Ok(()) => {}
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
                Err(error) => return Err(error),
            }
            let metadata = match fs::symlink_metadata(&path) {
                Ok(metadata) => metadata,
                Err(error) => {
                    let _ = fs::remove_dir(&path);
                    return Err(error);
                }
            };
            let temporary = Self {
                path,
                identity: (metadata.dev(), metadata.ino()),
                active: true,
            };
            fs::set_permissions(&temporary.path, fs::Permissions::from_mode(0o700))?;
            return Ok(temporary);
        }
        Err(io::Error::new(
            io::ErrorKind::AlreadyExists,
            "Cannot reserve private temporary directory",
        ))
    }

    fn owns_directory(&self) -> bool {
        fs::symlink_metadata(&self.path).is_ok_and(|metadata| {
            metadata.is_dir() && (metadata.dev(), metadata.ino()) == self.identity
        })
    }

    fn release(mut self) -> io::Result<PathBuf> {
        if !self.owns_directory() {
            return Err(io::Error::other("Temporary directory identity changed"));
        }
        fs::remove_dir(&self.path)?;
        self.active = false;
        Ok(self.path.clone())
    }
}

impl Drop for Temporary {
    fn drop(&mut self) {
        if self.active && self.owns_directory() {
            let _ = fs::remove_dir_all(&self.path);
        }
    }
}

#[cfg(test)]
#[path = "viewer_setup_tests.rs"]
mod tests;
