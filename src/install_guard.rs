use std::{
    fs::{self, DirBuilder, File, Metadata, OpenOptions, TryLockError},
    io,
    os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt},
    path::{Path, PathBuf},
};

pub(super) const NAMES: [&str; 6] = ["ccc", "csetup", "cready", "crdy", "cgo", "cclose"];
const FLAGS: i32 = if cfg!(target_os = "macos") {
    0x100 | 4
} else if cfg!(target_arch = "aarch64") {
    0o100000 | 0o4000
} else {
    0o400000 | 0o4000
};

/// Holds the exclusive install lock and any distinct previous build's marker lease until drop.
pub(super) struct Guard {
    pub root: PathBuf,
    pub skills: PathBuf,
    pub current: Option<PathBuf>,
    pub previous: Option<PathBuf>,
    _lock: File,
    _previous_lease: Option<File>,
}

unsafe extern "C" {
    fn getuid() -> u32;
}

fn invalid(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message)
}

fn validate(metadata: &Metadata, directory: bool, mode: Option<u32>) -> io::Result<()> {
    // SAFETY: getuid takes no arguments and has no memory safety preconditions.
    let uid = unsafe { getuid() };
    if metadata.uid() != uid
        || (directory && (!metadata.is_dir() || metadata.mode() & 0o022 != 0))
        || (!directory && (!metadata.is_file() || metadata.nlink() != 1))
        || mode.is_some_and(|mode| metadata.mode() & 0o7777 != mode)
    {
        return Err(invalid("Unsafe CCC directory or file"));
    }
    Ok(())
}

fn directories(home: &Path, components: &[&str], strict: usize) -> io::Result<PathBuf> {
    let mut path = home.to_path_buf();
    for (index, component) in components.iter().enumerate() {
        path.push(component);
        match DirBuilder::new().mode(0o700).create(&path) {
            Ok(()) => {}
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {}
            Err(error) => return Err(error),
        }
        validate(
            &fs::symlink_metadata(&path)?,
            true,
            (index >= strict).then_some(0o700),
        )?;
    }
    Ok(path)
}

pub(super) fn lease(path: &Path, create: bool) -> io::Result<File> {
    let file = OpenOptions::new()
        .read(true)
        .write(create)
        .create(create)
        .mode(0o600)
        .custom_flags(FLAGS)
        .open(path)?;
    let mode = create.then_some(0o600);
    validate(&file.metadata()?, false, mode)?;
    file.try_lock().map_err(|error| match error {
        TryLockError::Error(error) => error,
        TryLockError::WouldBlock => io::Error::new(
            io::ErrorKind::WouldBlock,
            "CCC is still using this build. Retry after active work completes.",
        ),
    })?;
    let held = file.metadata()?;
    let named = fs::symlink_metadata(path)?;
    validate(&held, false, mode)?;
    validate(&named, false, mode)?;
    if (held.dev(), held.ino()) != (named.dev(), named.ino()) {
        return Err(invalid("CCC lock identity changed"));
    }
    Ok(file)
}

fn build(root: &Path, name: &str) -> io::Result<Option<PathBuf>> {
    let link = root.join(name);
    let metadata = match fs::symlink_metadata(&link) {
        Ok(metadata) => metadata,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(error) => return Err(error),
    };
    if !metadata.file_type().is_symlink() {
        return Err(invalid("CCC version entry must be a symlink"));
    }
    let target = fs::read_link(link)?;
    if !target.is_absolute()
        || target.parent() != Some(root)
        || target
            .file_name()
            .and_then(|name| name.to_str())
            .is_none_or(|name| !name.starts_with("build-"))
        || fs::canonicalize(&target)?.as_os_str() != target.as_os_str()
    {
        return Err(invalid(
            "CCC version target must be a direct canonical build",
        ));
    }
    validate(&fs::symlink_metadata(&target)?, true, Some(0o700))?;
    validate(
        &fs::symlink_metadata(target.join(".ccc-owned"))?,
        false,
        None,
    )?;
    Ok(Some(target))
}

/// A busy distinct previous build aborts acquisition before the installer prepares a new build.
pub(super) fn acquire(home: &Path) -> io::Result<Guard> {
    if !home.is_absolute()
        || home.parent().is_none()
        || fs::canonicalize(home)?.as_os_str() != home.as_os_str()
        || !fs::symlink_metadata(home)?.is_dir()
    {
        return Err(invalid(
            "HOME must be an absolute canonical non-root directory",
        ));
    }
    let root = directories(home, &["Library", "Application Support", "CCC", "wave"], 2)?;
    let lock = lease(&root.join(".lock"), true)?;
    let current = build(&root, "current")?;
    let previous = build(&root, "previous")?;
    let previous_lease = previous
        .as_ref()
        .filter(|path| Some(path.as_path()) != current.as_deref())
        .map(|path| lease(&path.join(".ccc-owned"), false))
        .transpose()?;
    let skills = directories(home, &[".agents", "skills"], usize::MAX)?;
    for name in NAMES {
        let path = skills.join(name);
        match fs::symlink_metadata(&path) {
            Err(error) if error.kind() == io::ErrorKind::NotFound => continue,
            Err(error) => return Err(error),
            Ok(metadata) if metadata.file_type().is_symlink() => {}
            Ok(_) => return Err(invalid("CCC skill entry must be a managed symlink")),
        }
        let expected = root.join("current/.agents/skills").join(name);
        if fs::read_link(path)?.as_os_str() != expected.as_os_str() {
            return Err(invalid(
                "CCC skill symlink has an unexpected literal target",
            ));
        }
    }
    Ok(Guard {
        root,
        skills,
        current,
        previous,
        _lock: lock,
        _previous_lease: previous_lease,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{os::unix::fs::symlink, sync::atomic};

    struct Home(PathBuf);

    impl Home {
        fn new() -> Self {
            static NEXT_HOME: atomic::AtomicU64 = atomic::AtomicU64::new(0);
            loop {
                let nonce = NEXT_HOME.fetch_add(1, atomic::Ordering::Relaxed);
                let path =
                    std::env::temp_dir().join(format!("ccc-guard-{}-{nonce}", std::process::id()));
                match fs::create_dir(&path) {
                    Ok(()) => return Self(fs::canonicalize(path).unwrap()),
                    Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {}
                    Err(error) => panic!("failed to create test HOME: {error}"),
                }
            }
        }
    }

    impl Drop for Home {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn root_lock_and_literal_skill_targets() {
        let home = Home::new();
        let guard = acquire(&home.0).unwrap();
        assert!(guard.current.is_none() && guard.previous.is_none());
        assert_eq!(
            guard.root,
            home.0.join("Library/Application Support/CCC/wave")
        );
        assert_eq!(
            acquire(&home.0).err().unwrap().kind(),
            io::ErrorKind::WouldBlock
        );
        let skill = guard.skills.join(NAMES[0]);
        symlink(guard.root.join("current/.agents/skills/ccc"), &skill).unwrap();
        drop(guard);
        drop(acquire(&home.0).unwrap());
        fs::remove_file(&skill).unwrap();
        symlink("unexpected", skill).unwrap();
        assert!(acquire(&home.0).is_err());
        assert!(acquire(&home.0.join("..")).is_err());
    }

    #[test]
    fn distinct_previous_lease_is_retained() {
        let home = Home::new();
        let root = acquire(&home.0).unwrap().root.clone();
        let old = root.join("build-old");
        let new = root.join("build-new");
        for path in [&old, &new] {
            DirBuilder::new().mode(0o700).create(path).unwrap();
            fs::write(path.join(".ccc-owned"), b"").unwrap();
        }
        symlink(&old, root.join("previous")).unwrap();
        symlink(&new, root.join("current")).unwrap();
        let marker = File::open(old.join(".ccc-owned")).unwrap();
        marker.try_lock().unwrap();
        let error = acquire(&home.0).err().unwrap();
        assert_eq!(error.kind(), io::ErrorKind::WouldBlock);
        assert!(error.to_string().contains("CCC is still using this build."));
        drop(marker);
        let guard = acquire(&home.0).unwrap();
        assert_eq!(guard.current.as_ref(), Some(&new));
        assert_eq!(guard.previous.as_ref(), Some(&old));
        let marker = File::open(old.join(".ccc-owned")).unwrap();
        assert!(matches!(marker.try_lock(), Err(TryLockError::WouldBlock)));
        drop(guard);
        marker.try_lock().unwrap();
    }
}
