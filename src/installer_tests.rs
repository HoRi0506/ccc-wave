use super::{logging, owned_marker, remove_unreferenced};
use std::fs;
use std::io;
use std::os::unix::fs::{DirBuilderExt, MetadataExt, symlink};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

fn test_build(root: &Path) -> io::Result<(PathBuf, (u64, u64))> {
    static NEXT: AtomicU64 = AtomicU64::new(0);
    let root = root.canonicalize()?;
    loop {
        let nonce = NEXT.fetch_add(1, Ordering::Relaxed);
        let path = root.join(format!("build-{}-{nonce}", std::process::id()));
        match fs::DirBuilder::new().mode(0o700).create(&path) {
            Ok(()) => {
                let metadata = fs::symlink_metadata(&path)?;
                return Ok((path, (metadata.dev(), metadata.ino())));
            }
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(error) => return Err(error),
        }
    }
}

#[test]
fn logging_contract() {
    assert_eq!(logging(&[]).unwrap(), None);
    for value in ["on", "off"] {
        let args = [String::from("--logging"), value.into()];
        assert_eq!(logging(&args).unwrap(), Some(value));
    }
    for input in [
        "--logging",
        "--logging yes",
        "--other on",
        "--logging on extra",
    ] {
        let args = input
            .split_whitespace()
            .map(String::from)
            .collect::<Vec<_>>();
        assert_eq!(
            logging(&args).unwrap_err().kind(),
            std::io::ErrorKind::InvalidInput
        );
    }
}

#[test]
fn cleanup_requires_unreferenced_matching_directory() {
    let temp = std::env::temp_dir().canonicalize().unwrap();
    let (root, _) = test_build(&temp).unwrap();
    let (build, id) = test_build(&root).unwrap();
    for name in ["current", "previous"] {
        let link = root.join(name);
        symlink(&build, &link).unwrap();
        remove_unreferenced(&root, &build, id);
        assert!(build.is_dir());
        fs::remove_file(link).unwrap();
    }
    remove_unreferenced(&root, &build, (id.0, id.1.wrapping_add(1)));
    assert!(build.is_dir());
    symlink("build-missing", root.join("current")).unwrap();
    remove_unreferenced(&root, &build, id);
    assert!(build.is_dir());
    fs::remove_file(root.join("current")).unwrap();
    remove_unreferenced(&root, &build, id);
    assert!(!build.exists());
    fs::remove_dir(root).unwrap();
}

#[test]
fn owned_marker_requires_exact_version() {
    let temp = std::env::temp_dir().canonicalize().unwrap();
    let (root, _) = test_build(&temp).unwrap();
    let marker = root.join(".ccc-owned");
    assert!(!owned_marker(&root));
    for version in ["0.0.15", "0.0.16", "01.002.0003"] {
        fs::write(&marker, format!("ccc-wave {version}")).unwrap();
        assert!(owned_marker(&root), "{version}");
    }
    for contents in [
        "",
        "ccc-wave ",
        "ccc-wave 0.0",
        "ccc-wave 0.0.16.1",
        "ccc-wave .0.16",
        "ccc-wave 0..16",
        "ccc-wave 0.0.",
        "ccc-wave -1.0.16",
        "ccc-wave 0.0.+16",
        "ccc-wave 0.0.１６",
        "ccc-wave 0.0.16\n",
        "ccc-wave 0.0.16\r\n",
        "ccc-wave 0.0.16\0",
        "ccc-wave 0.0.16suffix",
        "ccc-wave  0.0.16",
        "ccc-wave\t0.0.16",
        "other 0.0.16",
    ] {
        fs::write(&marker, contents).unwrap();
        assert!(!owned_marker(&root), "{contents:?}");
    }
    fs::write(&marker, format!("ccc-wave {}.0.0", "1".repeat(128))).unwrap();
    assert!(!owned_marker(&root));
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn owned_marker_requires_regular_single_link_file() {
    let temp = std::env::temp_dir().canonicalize().unwrap();
    let (root, _) = test_build(&temp).unwrap();
    let marker = root.join(".ccc-owned");
    let other = root.join("marker-target");
    fs::write(&marker, b"ccc-wave 0.0.15").unwrap();
    assert!(owned_marker(&root));
    fs::hard_link(&marker, &other).unwrap();
    assert!(!owned_marker(&root));
    fs::remove_file(&other).unwrap();
    assert!(owned_marker(&root));
    fs::rename(&marker, &other).unwrap();
    symlink(&other, &marker).unwrap();
    assert!(!owned_marker(&root));
    fs::remove_file(&marker).unwrap();
    fs::create_dir(&marker).unwrap();
    assert!(!owned_marker(&root));
    fs::remove_dir_all(root).unwrap();
}
