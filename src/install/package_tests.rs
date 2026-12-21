use super::*;
use std::os::unix::fs::symlink;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU32, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

static NEXT: AtomicU32 = AtomicU32::new(0);

struct Scratch(PathBuf);

impl Scratch {
    fn new() -> Self {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_or(0, |d| d.subsec_nanos());
        let id = NEXT.fetch_add(1, Ordering::Relaxed);
        let name = format!("ccc-package-{}-{id}-{nanos}", std::process::id());
        let root = std::env::temp_dir().join(name);
        DirBuilder::new().mode(0o700).create(&root).unwrap();
        let scratch = Scratch(root);
        fs::create_dir_all(scratch.payload()).unwrap();
        DirBuilder::new()
            .mode(0o700)
            .create(scratch.dest())
            .unwrap();
        set_mode(&scratch.dest(), 0o700).unwrap();
        put(&scratch.stage().join("manage.py"), "manage", 0o644);
        put(&scratch.stage().join("diagnostics.py"), "diag", 0o755);
        scratch
    }

    fn stage(&self) -> PathBuf {
        self.0.join("stage")
    }

    fn payload(&self) -> PathBuf {
        self.0.join("stage/payload")
    }

    fn dest(&self) -> PathBuf {
        self.0.join("dest")
    }

    fn run(&self, linux_shared: bool) -> io::Result<()> {
        materialize(&self.stage(), &self.dest(), linux_shared)
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        unlock(&self.0);
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn unlock(path: &Path) {
    let Ok(meta) = fs::symlink_metadata(path) else {
        return;
    };
    if !meta.is_dir() {
        return;
    }
    let _ = set_mode(path, 0o700);
    if let Ok(entries) = fs::read_dir(path) {
        for entry in entries.flatten() {
            unlock(&entry.path());
        }
    }
}

fn put(path: &Path, text: &str, mode: u32) {
    fs::write(path, text).unwrap();
    set_mode(path, mode).unwrap();
}

fn mode_of(path: &Path) -> u32 {
    fs::symlink_metadata(path).unwrap().mode() & MODE_BITS
}

#[test]
fn copies_payload_helpers_and_marker() {
    let s = Scratch::new();
    put(&s.payload().join("bin.sh"), "#!/bin/sh", 0o700);
    put(&s.payload().join("data.txt"), "data", 0o600);
    fs::create_dir(s.payload().join("lib")).unwrap();
    put(&s.payload().join("lib/mod.py"), "x = 1", 0o600);
    s.run(false).unwrap();
    let dest = s.dest();
    assert_eq!(
        fs::read_to_string(dest.join("lib/mod.py")).unwrap(),
        "x = 1"
    );
    assert_eq!(mode_of(&dest.join("bin.sh")), 0o700);
    assert_eq!(mode_of(&dest.join("data.txt")), 0o600);
    assert_eq!(
        mode_of(&dest.join("lib")),
        mode_of(&s.payload().join("lib"))
    );
    for name in HELPERS {
        assert_eq!(mode_of(&dest.join(name)), 0o600);
    }
    assert_eq!(
        fs::read_to_string(dest.join("manage.py")).unwrap(),
        "manage"
    );
    let marker = fs::read_to_string(dest.join(OWNER_MARKER)).unwrap();
    assert_eq!(marker, format!("ccc-wave {}", env!("CARGO_PKG_VERSION")));
    assert_eq!(mode_of(&dest.join(OWNER_MARKER)), 0o600);
    assert_eq!(mode_of(&dest), 0o700);
    assert!(!dest.join(TARGET_DIR).exists());
}

#[test]
fn preserves_special_and_read_only_directory_modes() {
    let s = Scratch::new();
    let special = s.payload().join("special");
    fs::create_dir(&special).unwrap();
    put(&special.join("f"), "f", 0o600);
    set_mode(&special, 0o3755)
        .or_else(|_| set_mode(&special, 0o1755))
        .unwrap();
    let locked = s.payload().join("locked");
    fs::create_dir(&locked).unwrap();
    put(&locked.join("g"), "g", 0o600);
    set_mode(&locked, 0o555).unwrap();
    s.run(false).unwrap();
    let source = mode_of(&special);
    assert_ne!(source & 0o1000, 0);
    assert_eq!(mode_of(&s.dest().join("special")), source);
    assert_eq!(mode_of(&s.dest().join("locked")), 0o555);
    let copied = fs::read_to_string(s.dest().join("locked/g")).unwrap();
    assert_eq!(copied, "g");
}

#[test]
fn secures_shared_before_restoring_read_only_target() {
    let s = Scratch::new();
    let target = s.payload().join(TARGET_DIR);
    fs::create_dir(&target).unwrap();
    put(&target.join("tool"), "t", 0o700);
    let shared = target.join(SHARED_DIR);
    fs::create_dir(&shared).unwrap();
    set_mode(&shared, 0o755).unwrap();
    set_mode(&target, 0o555).unwrap();
    s.run(true).unwrap();
    let out = s.dest().join(TARGET_DIR);
    assert_eq!(mode_of(&out), 0o555);
    assert_eq!(mode_of(&out.join(SHARED_DIR)), 0o700);
    assert_eq!(mode_of(&out.join("tool")), 0o700);
}

#[test]
fn creates_shared_under_read_only_target() {
    let s = Scratch::new();
    let target = s.payload().join(TARGET_DIR);
    fs::create_dir(&target).unwrap();
    set_mode(&target, 0o555).unwrap();
    s.run(true).unwrap();
    let out = s.dest().join(TARGET_DIR);
    assert_eq!(mode_of(&out), 0o555);
    assert!(fs::symlink_metadata(out.join(SHARED_DIR)).unwrap().is_dir());
    assert_eq!(mode_of(&out.join(SHARED_DIR)), 0o700);
}

#[test]
fn creates_missing_target_and_shared() {
    let s = Scratch::new();
    s.run(true).unwrap();
    let out = s.dest().join(TARGET_DIR);
    assert_eq!(mode_of(&out), 0o700);
    assert_eq!(mode_of(&out.join(SHARED_DIR)), 0o700);
}

#[test]
fn skips_shared_when_disabled() {
    let s = Scratch::new();
    fs::create_dir(s.payload().join(TARGET_DIR)).unwrap();
    s.run(false).unwrap();
    assert!(!s.dest().join(TARGET_DIR).join(SHARED_DIR).exists());
}

#[test]
fn secures_existing_shared_without_linux() {
    let s = Scratch::new();
    let shared = s.payload().join("target/ccc-shared");
    let nested = s.payload().join("lib/target/ccc-shared");
    for dir in [&shared, &nested] {
        fs::create_dir_all(dir).unwrap();
        set_mode(dir, 0o755).unwrap();
    }
    put(&shared.join("viewer"), "binary", 0o700);
    set_mode(&s.payload().join(TARGET_DIR), 0o555).unwrap();
    s.run(false).unwrap();
    let out = s.dest().join(TARGET_DIR);
    assert_eq!(mode_of(&out), 0o555);
    assert_eq!(mode_of(&out.join(SHARED_DIR)), 0o700);
    let viewer = out.join("ccc-shared/viewer");
    assert_eq!(fs::read_to_string(&viewer).unwrap(), "binary");
    assert_eq!(mode_of(&viewer), 0o700);
    assert_eq!(mode_of(&s.dest().join("lib/target/ccc-shared")), 0o755);
    assert_eq!(mode_of(&shared), 0o755);
}

#[test]
fn rejects_invalid_shared_without_linux() {
    let s = Scratch::new();
    let target = s.payload().join(TARGET_DIR);
    fs::create_dir(&target).unwrap();
    put(&target.join(SHARED_DIR), "file", 0o600);
    let err = s.run(false).unwrap_err();
    assert_eq!(err.kind(), io::ErrorKind::InvalidData);
}

#[test]
fn rejects_symlinked_payload_entry() {
    let s = Scratch::new();
    symlink("/etc", s.payload().join("link")).unwrap();
    let err = s.run(false).unwrap_err();
    assert_eq!(err.kind(), io::ErrorKind::InvalidData);
}

#[test]
fn rejects_symlinked_helper() {
    let s = Scratch::new();
    let helper = s.stage().join("manage.py");
    fs::remove_file(&helper).unwrap();
    symlink("diagnostics.py", &helper).unwrap();
    let err = s.run(false).unwrap_err();
    assert_eq!(err.kind(), io::ErrorKind::InvalidData);
}

#[test]
fn rejects_symlinked_payload_root() {
    let s = Scratch::new();
    fs::remove_dir(s.payload()).unwrap();
    let other = s.0.join("other");
    fs::create_dir(&other).unwrap();
    symlink(&other, s.payload()).unwrap();
    let err = s.run(false).unwrap_err();
    assert_eq!(err.kind(), io::ErrorKind::InvalidData);
}

#[test]
fn refuses_to_overwrite_existing_entries() {
    let s = Scratch::new();
    put(&s.payload().join("manage.py"), "shadow", 0o600);
    let err = s.run(false).unwrap_err();
    assert_eq!(err.kind(), io::ErrorKind::AlreadyExists);
}
