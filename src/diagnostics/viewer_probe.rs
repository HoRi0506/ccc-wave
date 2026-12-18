use std::ffi::{CStr, CString, c_char, c_int};
use std::fs::{self, File, Metadata};
use std::io::Read;
use std::os::fd::{AsRawFd, FromRawFd, RawFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{FileTypeExt, MetadataExt};
use std::os::unix::net::UnixDatagram;
use std::path::{Component, Path};

#[cfg(target_os = "linux")]
const AT_FDCWD: c_int = -100;
#[cfg(target_os = "macos")]
const AT_FDCWD: c_int = -2;
// O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC.
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
const DIR_FLAGS: c_int = 0x000b_0000;
#[cfg(all(target_os = "linux", target_arch = "aarch64"))]
const DIR_FLAGS: c_int = 0x0008_c000;
#[cfg(target_os = "macos")]
const DIR_FLAGS: c_int = 0x0110_0100;
// O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK.
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
const FILE_FLAGS: c_int = 0x000a_0800;
#[cfg(all(target_os = "linux", target_arch = "aarch64"))]
const FILE_FLAGS: c_int = 0x0008_8800;
#[cfg(target_os = "macos")]
const FILE_FLAGS: c_int = 0x0100_0104;
#[cfg(target_os = "linux")]
const SOCKET_PREFIX: &str = "/tmp/ccc-live-";
#[cfg(target_os = "macos")]
const SOCKET_PREFIX: &str = "/private/tmp/ccc-live-";

unsafe extern "C" {
    fn openat(fd: c_int, path: *const c_char, flags: c_int, ...) -> c_int;
    fn getuid() -> u32;
}

pub(super) fn live(base: &Path) -> bool {
    probe(base).is_some()
}

fn child(dir: RawFd, name: &CStr, flags: c_int) -> Option<File> {
    // SAFETY: name is NUL terminated; these flags never request creation,
    // so openat needs no variadic mode argument. dir remains open throughout.
    let fd = unsafe { openat(dir, name.as_ptr(), flags) };
    if fd < 0 {
        return None;
    }
    // SAFETY: successful openat returns a new descriptor owned by this call.
    Some(unsafe { File::from_raw_fd(fd) })
}

fn directory(path: &Path) -> Option<File> {
    if !path.is_absolute() {
        return None;
    }
    let mut dir = child(AT_FDCWD, c"/", DIR_FLAGS)?;
    for component in path.components() {
        match component {
            Component::RootDir => {}
            Component::Normal(name) => {
                let name = CString::new(name.as_bytes()).ok()?;
                dir = child(dir.as_raw_fd(), &name, DIR_FLAGS)?;
            }
            _ => return None,
        }
    }
    Some(dir)
}

fn owned(metadata: &Metadata, uid: u32, mode: u32) -> bool {
    metadata.uid() == uid && metadata.mode() & 0o7777 == mode
}

fn private_directory(dir: &File, uid: u32) -> Option<Metadata> {
    let metadata = dir.metadata().ok()?;
    (metadata.is_dir() && owned(&metadata, uid, 0o700)).then_some(metadata)
}

fn private_file(file: &File, uid: u32) -> Option<()> {
    let metadata = file.metadata().ok()?;
    (metadata.is_file() && metadata.nlink() == 1 && owned(&metadata, uid, 0o600)).then_some(())
}

fn read_text(dir: &File, name: &CStr, limit: u64, uid: u32) -> Option<String> {
    let mut file = child(dir.as_raw_fd(), name, FILE_FLAGS)?;
    private_file(&file, uid)?;
    let mut bytes = Vec::new();
    (&mut file).take(limit + 1).read_to_end(&mut bytes).ok()?;
    if bytes.len() as u64 > limit {
        return None;
    }
    private_file(&file, uid)?;
    String::from_utf8(bytes).ok()
}

fn endpoint<'a>(viewer: &'a str, key: &str) -> Option<&'a Path> {
    if key.len() != 64
        || !key
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
    {
        return None;
    }
    let prefix = format!(
        "CCC · 읽기 전용 · 브라우저에서 열기 http://127.0.0.1:49364/#{key}\nCCC_LIVE_SOCKET="
    );
    let address = viewer.strip_prefix(&prefix)?.strip_suffix('\n')?;
    let name = address
        .strip_prefix(SOCKET_PREFIX)?
        .strip_suffix("/events")?;
    if name.len() != 8
        || !name
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
    {
        return None;
    }
    Some(Path::new(address))
}

fn same_file(left: &Metadata, right: &Metadata) -> bool {
    left.dev() == right.dev() && left.ino() == right.ino()
}

fn socket_info(path: &Path, parent: &File, uid: u32) -> Option<Metadata> {
    if fs::canonicalize(path).ok()? != path {
        return None;
    }
    let held = private_directory(parent, uid)?;
    let current = fs::symlink_metadata(path.parent()?).ok()?;
    if !current.is_dir() || !owned(&current, uid, 0o700) || !same_file(&held, &current) {
        return None;
    }
    let metadata = fs::symlink_metadata(path).ok()?;
    (metadata.file_type().is_socket() && owned(&metadata, uid, 0o700)).then_some(metadata)
}

fn probe(base: &Path) -> Option<()> {
    // SAFETY: getuid takes no arguments and returns the real process uid.
    let uid = unsafe { getuid() };
    let dashboard = directory(&base.join("dashboard"))?;
    private_directory(&dashboard, uid)?;
    let key = read_text(&dashboard, c"key", 64, uid)?;
    let viewer = read_text(&dashboard, c"viewer", 1024, uid)?;
    let path = endpoint(&viewer, &key)?;
    let parent = directory(path.parent()?)?;
    let before = socket_info(path, &parent, uid)?;
    let socket = UnixDatagram::unbound().ok()?;
    socket.connect(path).ok()?;
    let after = socket_info(path, &parent, uid)?;
    same_file(&before, &after).then_some(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::ErrorKind;
    use std::os::unix::fs::{PermissionsExt, symlink};
    use std::path::PathBuf;
    use std::time::{SystemTime, UNIX_EPOCH};

    struct Fixture(PathBuf);

    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn mode(path: &Path, value: u32) {
        fs::set_permissions(path, fs::Permissions::from_mode(value)).unwrap();
    }

    #[test]
    fn checks_private_files_and_connects_without_sending() {
        let mut nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .subsec_nanos()
            ^ std::process::id();
        let fixture = loop {
            let root = PathBuf::from(format!("{SOCKET_PREFIX}{nonce:08x}"));
            match fs::create_dir(&root) {
                Ok(()) => break Fixture(root),
                Err(error) if error.kind() == ErrorKind::AlreadyExists => {
                    nonce = nonce.wrapping_add(1);
                }
                Err(error) => panic!("could not create test directory: {error}"),
            }
        };
        let root = &fixture.0;
        mode(root, 0o700);
        let dashboard = root.join("dashboard");
        fs::create_dir(&dashboard).unwrap();
        mode(&dashboard, 0o700);
        let key = "a".repeat(64);
        let key_path = dashboard.join("key");
        fs::write(&key_path, &key).unwrap();
        mode(&key_path, 0o600);
        let address = root.join("events");
        let receiver = UnixDatagram::bind(&address).unwrap();
        mode(&address, 0o700);
        receiver.set_nonblocking(true).unwrap();
        let viewer = format!(
            "CCC · 읽기 전용 · 브라우저에서 열기 http://127.0.0.1:49364/#{key}\nCCC_LIVE_SOCKET={}\n",
            address.display()
        );
        let viewer_path = dashboard.join("viewer");
        fs::write(&viewer_path, &viewer).unwrap();
        mode(&viewer_path, 0o600);
        assert!(live(root));
        assert_eq!(
            receiver.recv(&mut [0; 1]).unwrap_err().kind(),
            ErrorKind::WouldBlock
        );
        mode(&key_path, 0o640);
        assert!(!live(root));
        mode(&key_path, 0o600);
        fs::hard_link(&key_path, root.join("linked-key")).unwrap();
        assert!(!live(root));
        fs::remove_file(root.join("linked-key")).unwrap();
        fs::write(&viewer_path, format!("{viewer}\n")).unwrap();
        assert!(!live(root));
        fs::write(&viewer_path, &viewer).unwrap();
        symlink(root, root.join("alias")).unwrap();
        assert!(!live(&root.join("alias")));
        mode(&address, 0o600);
        assert!(!live(root));
    }
}
