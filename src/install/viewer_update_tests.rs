use super::*;
use std::os::unix::fs::{DirBuilderExt, symlink};
use std::sync::atomic::{AtomicU64, Ordering};

fn tmp(tag: &str) -> PathBuf {
    static NEXT: AtomicU64 = AtomicU64::new(0);
    loop {
        let counter = NEXT.fetch_add(1, Ordering::Relaxed);
        let dir =
            std::env::temp_dir().join(format!("ccc-update-{}-{tag}-{counter}", std::process::id()));
        match fs::DirBuilder::new().mode(0o700).create(&dir) {
            Ok(()) => return fs::canonicalize(dir).unwrap(),
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(error) => panic!("Cannot create viewer update test directory: {error}"),
        }
    }
}

fn build(wave: &Path, name: &str, server: &str) -> PathBuf {
    let dir = wave.join(name);
    fs::create_dir_all(dir.join("target/ccc-shared")).unwrap();
    fs::write(dir.join(SERVER), server).unwrap();
    dir
}

#[test]
fn decisions_follow_platform_live_endpoint_and_comparison() {
    let no = || -> bool { unreachable!() };
    assert_eq!(decide(false, false, || true, no), Decision::Offline);
    assert_eq!(decide(true, false, || true, no), Decision::Offline);
    assert_eq!(decide(false, false, || false, no), Decision::Helper);
    assert_eq!(decide(false, true, no, || true), Decision::Unchanged);
    assert_eq!(decide(false, true, no, || false), Decision::Helper);
    assert_eq!(decide(true, true, no, || true), Decision::Helper);
}

#[test]
fn endpoint_parser_and_absence_require_exact_layout() {
    let base = tmp("viewer");
    fs::create_dir(base.join("dashboard")).unwrap();
    let path = base.join("dashboard/viewer");
    let parse = |text: &str| {
        let _ = fs::remove_file(&path);
        fs::write(&path, text).unwrap();
        endpoint(&path, &base)
    };
    let socket = base.join("ccc-live-ab_9xyz0/events");
    let ok = format!("CCC_LIVE_SOCKET={}", socket.display());
    for text in [
        format!("{ok}\n"),
        format!("key\n{ok}"),
        format!("key\n{ok}\nmore\n"),
        format!("key\n {ok}\n"),
        format!("{}\n{ok}\n", "k".repeat(4096)),
        format!("key\n{}\n", ok.replace("ab_9xyz0", "abcdefg")),
        format!("key\n{}\n", ok.replace("ab_9xyz0", "abcdefgH")),
        format!("key\n{}\n", ok.replace("/events", "/event")),
    ] {
        assert_eq!(parse(&text), None, "{text:?}");
    }
    assert_eq!(parse(&format!("key\n{ok}\n")), Some(socket.clone()));
    assert!(endpoint_absent(&base, &base));
    assert!(!endpoint_absent(&base, Path::new("/tmp")));
    fs::create_dir(socket.parent().unwrap()).unwrap();
    fs::write(&socket, "").unwrap();
    assert!(!endpoint_absent(&base, &base));
    fs::rename(&path, base.join("real")).unwrap();
    symlink(base.join("real"), &path).unwrap();
    assert_eq!(endpoint(&path, &base), None);
    fs::remove_dir_all(base).unwrap();
}

#[test]
fn stream_compare_handles_short_reads_and_bounds() {
    let data = vec![7u8; 2 * CHUNK as usize + 3];
    let len = data.len() as u64;
    let mut split = (&data[..5]).chain(&data[5..]);
    assert!(same_stream(&mut split, &mut data.as_slice(), len));
    let mut other = data.clone();
    other[CHUNK as usize + 1] = 8;
    assert!(!same_stream(
        &mut data.as_slice(),
        &mut other.as_slice(),
        len
    ));
    assert!(!same_stream(&mut data.as_slice(), &mut data.as_slice(), 4));
    assert!(!same_stream(&mut &data[..4], &mut &data[..4], len));
}

#[test]
fn unchanged_requires_identical_regular_previous_sibling() {
    let wave = tmp("wave");
    let dest = build(&wave, "build-new", "server");
    let previous = wave.join("previous");
    let point = |target: &PathBuf| {
        let _ = fs::remove_file(&previous);
        symlink(target, &previous).unwrap();
    };
    assert!(!unchanged_server(&dest));
    let old = build(&wave, "build-old", "server");
    point(&old);
    assert!(unchanged_server(&dest));
    for bytes in ["sErver", "server!", ""] {
        fs::write(old.join(SERVER), bytes).unwrap();
        assert!(!unchanged_server(&dest));
    }
    fs::remove_file(old.join(SERVER)).unwrap();
    symlink(dest.join(SERVER), old.join(SERVER)).unwrap();
    assert!(!unchanged_server(&dest));
    let other = build(&wave, "other", "server");
    let nested = build(&dest, "build-x", "server");
    for target in [&dest, &other, &nested] {
        point(target);
        assert!(!unchanged_server(&dest));
    }
    fs::remove_dir_all(wave).unwrap();
}
