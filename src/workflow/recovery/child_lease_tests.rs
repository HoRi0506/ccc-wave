#[path = "lease_fixture.rs"]
mod lease_fixture;

use super::child_lease::ccc_child_lease;
use lease_fixture::{
    COUNT, CREATE, PLANTED, TempFolder, assert_cloexec, assert_lease_name, await_released, call,
    call_bytes, create, entries, private_dir, probe_in_parallel, write_mode,
};
use std::ffi::OsStr;
use std::fs::{self, Permissions};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{MetadataExt, PermissionsExt, symlink};
use std::process::Command;

#[test]
fn create_publishes_unique_private_cloexec_files() {
    let folder = TempFolder::new();
    let leases = [create(&folder.0), create(&folder.0)];
    let mut published = Vec::new();
    for entry in fs::read_dir(&folder.0).unwrap() {
        let entry = entry.unwrap();
        assert_lease_name(entry.file_name().to_str().unwrap());
        let meta = fs::symlink_metadata(entry.path()).unwrap();
        assert!(meta.is_file());
        assert_eq!(meta.mode() & 0o7777, 0o600);
        assert_eq!(meta.nlink(), 1);
        published.push((meta.dev(), meta.ino()));
    }
    assert_eq!(published.len(), 2);
    for lease in &leases {
        let meta = lease.metadata().unwrap();
        assert!(published.contains(&(meta.dev(), meta.ino())));
        assert_cloexec(lease);
    }
}

#[test]
fn parallel_probes_count_held_leases_until_drop() {
    let folder = TempFolder::new();
    let first = create(&folder.0);
    let second = create(&folder.0);
    probe_in_parallel(&folder.0, 2);
    drop(first);
    await_released(&folder.0, 1);
    drop(second);
    await_released(&folder.0, 0);
    // Probes of unlocked files must not mistake each other for a holder.
    probe_in_parallel(&folder.0, 0);
    assert_eq!(entries(&folder.0), 2, "lease files are permanent");
}

#[test]
fn duplicated_and_inherited_descriptors_keep_lease() {
    let folder = TempFolder::new();
    let lease = create(&folder.0);
    let duplicate = lease.try_clone().unwrap();
    drop(lease);
    assert_eq!(call(COUNT, &folder.0), 1);

    let mut command = Command::new("sleep");
    command.arg("60").stdin(duplicate);
    let mut child = command.spawn().unwrap();
    // Dropping the command closes the parent's last descriptor.
    drop(command);
    let held = call(COUNT, &folder.0);
    child.kill().unwrap();
    child.wait().unwrap();
    assert_eq!(held, 1);
    await_released(&folder.0, 0);
}

#[test]
fn invalid_names_are_ignored() {
    let folder = TempFolder::new();
    let _lease = create(&folder.0);
    // Broad modes would fail the scan if any of these names were accepted.
    for name in [
        ".child-.lock",
        "child-0123456789ab4def8123456789abcdef.lock",
        ".child-0123456789ab4def8123456789abcde.lock",
        ".child-0123456789ab4def8123456789abcdef0.lock",
        ".child-0123456789AB4DEF8123456789ABCDEF.lock",
        ".child-0123456789ab4def8123456789abcdeg.lock",
        ".child-0123456789ab4def8123456789abcdef.lock.bak",
    ] {
        write_mode(&folder.0.join(name), 0o644);
        assert_eq!(call(COUNT, &folder.0), 1, "{name}");
    }
}

#[test]
fn broad_non_v4_leases_fail_the_scan() {
    let folder = TempFolder::new();
    let _lease = create(&folder.0);
    // Like the legacy Python scanner, accept any 32 lowercase hex digits,
    // whatever the UUID version (first name) or variant (second name).
    for name in [
        ".child-0123456789ab1def8123456789abcdef.lock",
        ".child-0123456789ab4defc123456789abcdef.lock",
    ] {
        let planted = folder.0.join(name);
        write_mode(&planted, 0o644);
        assert_eq!(call(COUNT, &folder.0), -1, "{name}");
        fs::remove_file(&planted).unwrap();
        assert_eq!(call(COUNT, &folder.0), 1, "after {name}");
    }
}

#[test]
fn unsafe_lease_entries_fail_the_scan() {
    let folder = TempFolder::new();
    let _lease = create(&folder.0);
    let target = folder.0.join("target");
    let planted = folder.0.join(PLANTED);
    write_mode(&target, 0o600);
    let rejected_then_removed = |label: &str| {
        assert_eq!(call(COUNT, &folder.0), -1, "{label}");
        fs::remove_file(&planted).unwrap();
        assert_eq!(call(COUNT, &folder.0), 1, "after {label}");
    };

    symlink(&target, &planted).unwrap();
    rejected_then_removed("symlink");
    fs::hard_link(&target, &planted).unwrap();
    rejected_then_removed("hardlink");
    for mode in [0o640, 0o620, 0o610, 0o604, 0o602, 0o601] {
        write_mode(&planted, mode);
        rejected_then_removed(&format!("mode {mode:o}"));
    }
    let mut mkfifo = Command::new("mkfifo");
    mkfifo.args(["-m", "600"]).arg(&planted);
    assert!(mkfifo.status().unwrap().success());
    rejected_then_removed("fifo");
}

#[test]
fn unsafe_folders_are_rejected() {
    let root = TempFolder::new();
    let real = root.0.join("real");
    let alias = root.0.join("alias");
    private_dir(&real);
    symlink(&real, &alias).unwrap();
    for op in [CREATE, COUNT] {
        assert_eq!(call(op, &alias), -1, "op {op} symlink");
        assert_eq!(call(op, &root.0.join("missing")), -1);
        for mode in [0o750, 0o705, 0o777] {
            fs::set_permissions(&real, Permissions::from_mode(mode)).unwrap();
            assert_eq!(call(op, &real), -1, "op {op} mode {mode:o}");
        }
        fs::set_permissions(&real, Permissions::from_mode(0o700)).unwrap();
    }
    assert_eq!(entries(&real), 0);
    assert_eq!(call(COUNT, &real), 0);
}

#[test]
fn malformed_wire_is_rejected_without_side_effects() {
    let folder = TempFolder::new();
    let path = folder.0.as_os_str().as_bytes();
    // Climb to the root so the relative path names the same valid folder.
    let depth = std::env::current_dir().unwrap().components().count();
    let relative = ["../".repeat(depth).as_bytes(), &path[1..]].concat();
    let resolved = fs::canonicalize(OsStr::from_bytes(&relative)).unwrap();
    assert_eq!(resolved, folder.0);
    for op in [0, 3, b'1', b'2', u8::MAX] {
        assert_eq!(call(op, &folder.0), -1, "op {op}");
    }
    let wrapping = std::ptr::without_provenance::<u8>(usize::MAX - 8);
    for op in [CREATE, COUNT] {
        assert_eq!(call_bytes(op, &relative), -1, "relative path");
        for suffix in ["\0", "\0/x"] {
            let nul = [path, suffix.as_bytes()].concat();
            assert_eq!(call_bytes(op, &nul), -1, "NUL");
        }
        let mut wire = [&[op][..], path].concat();
        wire.resize(4098, b'/');
        for n in [i64::MIN, -1, 0, 1, 4098, i64::MAX] {
            // SAFETY: each length must be rejected before any read.
            let result = unsafe { ccc_child_lease(wire.as_ptr(), n) };
            assert_eq!(result, -1, "length {n}");
        }
    }
    for (data, n) in [(std::ptr::null(), 2), (wrapping, 4097)] {
        // SAFETY: null and wrapping ranges must be rejected before any read.
        assert_eq!(unsafe { ccc_child_lease(data, n) }, -1);
    }
    assert_eq!(entries(&folder.0), 0);
}
