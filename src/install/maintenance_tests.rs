use super::*;
use std::{
    fs::{DirBuilder, File},
    os::unix::fs::{DirBuilderExt, symlink},
    sync::atomic::{AtomicU64, Ordering},
};

struct Home(PathBuf);

impl Home {
    fn new() -> Self {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        loop {
            let nonce = NEXT.fetch_add(1, Ordering::Relaxed);
            let path = std::env::temp_dir()
                .join(format!("ccc-maintenance-{}-{nonce}", std::process::id()));
            match DirBuilder::new().mode(0o700).create(&path) {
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

struct Fixture {
    home: Home,
    root: PathBuf,
    current: PathBuf,
    previous: PathBuf,
}

impl Fixture {
    fn new() -> Self {
        let home = Home::new();
        let root = install_guard::acquire(&home.0).unwrap().root.clone();
        let current = root.join("build-new");
        let previous = root.join("build-old");
        for build in [&current, &previous] {
            DirBuilder::new().mode(0o700).create(build).unwrap();
            fs::write(build.join(".ccc-owned"), b"ccc-wave 1.2.3").unwrap();
            for name in install_guard::NAMES {
                write(&build.join(".agents/skills").join(name).join("SKILL.md"));
            }
        }
        symlink(&current, root.join("current")).unwrap();
        symlink(&previous, root.join("previous")).unwrap();
        for name in install_guard::NAMES {
            symlink(
                root.join("current/.agents/skills").join(name),
                home.0.join(".agents/skills").join(name),
            )
            .unwrap();
        }
        Self {
            home,
            root,
            current,
            previous,
        }
    }

    fn assert_live(&self) {
        assert_eq!(
            fs::read_link(self.root.join("current")).unwrap(),
            self.current
        );
        assert_eq!(
            fs::read_link(self.root.join("previous")).unwrap(),
            self.previous
        );
        assert!(self.current.is_dir() && self.previous.is_dir());
        for name in install_guard::NAMES {
            assert_eq!(
                fs::read_link(self.home.0.join(".agents/skills").join(name)).unwrap(),
                self.root.join("current/.agents/skills").join(name)
            );
        }
    }
}

fn write(path: &Path) {
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, b"retained").unwrap();
}

#[test]
fn absent_current_fails_without_creating_install_directories() {
    for rollback in [false, true] {
        let home = Home::new();
        let error = super::super::maintain(&home.0, rollback).unwrap_err();
        assert_eq!(error.to_string(), "Run ccc-wave setup first");
        assert_eq!(fs::read_dir(&home.0).unwrap().count(), 0);
    }
}

#[test]
fn uninstall_removes_only_referenced_builds_and_managed_links() {
    let fixture = Fixture::new();
    let base = fixture.root.parent().unwrap();
    let retained = [
        base.join("dashboard/keep"),
        base.join("viewer/keep"),
        base.join("logs/keep"),
        fixture.home.0.join("projects/keep"),
        fixture.home.0.join(".agents/skills/foreign/SKILL.md"),
        fixture.root.join("build-unreferenced/keep"),
        fixture.root.join("foreign"),
    ];
    for path in &retained {
        write(path);
    }
    let skills = fixture.home.0.join(".agents/skills");
    let helper = skills.join("ccc-b-prepare");
    symlink("foreign-helper", &helper).unwrap();
    fs::remove_file(skills.join("cclose")).unwrap();
    assert!(super::super::maintain(&fixture.home.0, false).unwrap());
    for name in install_guard::NAMES {
        assert!(fs::symlink_metadata(skills.join(name)).is_err());
    }
    for path in [
        fixture.root.join("current"),
        fixture.root.join("previous"),
        fixture.current.clone(),
        fixture.previous.clone(),
    ] {
        assert!(fs::symlink_metadata(path).is_err());
    }
    for path in retained {
        assert_eq!(fs::read(path).unwrap(), b"retained");
    }
    assert_eq!(fs::read_link(helper).unwrap(), Path::new("foreign-helper"));
}

#[test]
fn root_current_and_previous_locks_block_uninstall() {
    let fixture = Fixture::new();
    for path in [
        fixture.root.join(".lock"),
        fixture.current.join(".ccc-owned"),
        fixture.previous.join(".ccc-owned"),
    ] {
        let lock = File::open(path).unwrap();
        lock.try_lock().unwrap();
        let error = super::super::maintain(&fixture.home.0, false).unwrap_err();
        assert_eq!(error.kind(), io::ErrorKind::WouldBlock);
        fixture.assert_live();
    }
}

#[test]
fn invalid_markers_block_both_commands_before_removal_or_swap() {
    for rollback in [false, true] {
        for previous in [false, true] {
            let fixture = Fixture::new();
            let build = if previous {
                &fixture.previous
            } else {
                &fixture.current
            };
            fs::write(build.join(".ccc-owned"), b"ccc-wave 1.2.3\n").unwrap();
            assert!(super::super::maintain(&fixture.home.0, rollback).is_err());
            fixture.assert_live();
        }
    }
}

#[test]
fn foreign_skill_link_prevents_uninstall() {
    let fixture = Fixture::new();
    let skill = fixture.home.0.join(".agents/skills/ccc");
    fs::remove_file(&skill).unwrap();
    symlink("foreign", &skill).unwrap();
    assert!(super::super::maintain(&fixture.home.0, false).is_err());
    assert_eq!(fs::read_link(skill).unwrap(), Path::new("foreign"));
    assert!(fixture.current.is_dir() && fixture.previous.is_dir());
    assert_eq!(
        fs::read_link(fixture.root.join("current")).unwrap(),
        fixture.current
    );
}

#[test]
fn uninstall_handles_shared_build_and_absent_previous() {
    for shared in [false, true] {
        let fixture = Fixture::new();
        fs::remove_file(fixture.root.join("previous")).unwrap();
        if shared {
            symlink(&fixture.current, fixture.root.join("previous")).unwrap();
        }
        assert!(super::super::maintain(&fixture.home.0, false).unwrap());
        assert!(!fixture.current.exists());
        assert!(fixture.previous.is_dir());
        assert!(fs::symlink_metadata(fixture.root.join("previous")).is_err());
    }
}

#[test]
fn rollback_swaps_links_and_retains_both_builds() {
    let fixture = Fixture::new();
    let active = File::open(fixture.current.join(".ccc-owned")).unwrap();
    active.try_lock().unwrap();
    assert!(super::super::maintain(&fixture.home.0, true).unwrap());
    assert_eq!(
        fs::read_link(fixture.root.join("current")).unwrap(),
        fixture.previous
    );
    assert_eq!(
        fs::read_link(fixture.root.join("previous")).unwrap(),
        fixture.current
    );
    assert!(super::super::owned_marker(&fixture.current));
    assert!(super::super::owned_marker(&fixture.previous));
    for name in install_guard::NAMES {
        assert_eq!(
            fs::read_link(fixture.home.0.join(".agents/skills").join(name)).unwrap(),
            fixture.root.join("current/.agents/skills").join(name)
        );
    }
}

#[test]
fn rollback_requires_previous() {
    let fixture = Fixture::new();
    fs::remove_file(fixture.root.join("previous")).unwrap();
    assert!(super::super::maintain(&fixture.home.0, true).is_err());
    assert_eq!(
        fs::read_link(fixture.root.join("current")).unwrap(),
        fixture.current
    );
    assert!(fixture.current.is_dir() && fixture.previous.is_dir());
}
