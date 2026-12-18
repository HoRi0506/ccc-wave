use super::*;
use std::os::unix::fs::symlink;

fn fixture() -> (Temporary, PathBuf, PathBuf) {
    let parent = fs::canonicalize(std::env::temp_dir()).unwrap();
    let temporary = Temporary::new(&parent, "ccc-viewer-test-").unwrap();
    let base = temporary.path.join("base");
    let sockets = temporary.path.join("sockets");
    private_directory(&base).unwrap();
    private_directory(&sockets).unwrap();
    (temporary, base, sockets)
}

#[test]
fn production_socket_root_matches_platform() {
    #[cfg(target_os = "macos")]
    assert_eq!(SOCKET_ROOT, "/private/tmp");
    #[cfg(target_os = "linux")]
    assert_eq!(SOCKET_ROOT, "/tmp");
}

#[test]
fn creates_exact_viewer_and_private_files_without_leaving_socket_directory() {
    let (_temporary, base, sockets) = fixture();
    initialize_with(&base, &sockets).unwrap();
    let dashboard = base.join("dashboard");
    let key = fs::read_to_string(dashboard.join("key")).unwrap();
    assert_eq!(key.len(), 64);
    assert!(
        key.bytes()
            .all(|byte| { byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase() })
    );
    let viewer = fs::read_to_string(dashboard.join("viewer")).unwrap();
    let lines: Vec<_> = viewer.lines().collect();
    assert_eq!(lines.len(), 2);
    let endpoint = lines[1].strip_prefix("CCC_LIVE_SOCKET=").unwrap();
    let endpoint = Path::new(endpoint);
    assert_eq!(endpoint.file_name().unwrap(), "events");
    let folder = endpoint.parent().unwrap();
    assert_eq!(folder.parent(), Some(sockets.as_path()));
    let suffix = folder
        .file_name()
        .unwrap()
        .to_str()
        .unwrap()
        .strip_prefix("ccc-live-")
        .unwrap();
    assert_eq!(suffix.len(), 8);
    assert!(
        suffix
            .bytes()
            .all(|byte| { byte.is_ascii_lowercase() || byte.is_ascii_digit() })
    );
    assert!(!folder.exists());
    assert_eq!(
        viewer,
        format!(
            "CCC · 읽기 전용 · 브라우저에서 열기 http://127.0.0.1:49364/#{key}\nCCC_LIVE_SOCKET={}\n",
            endpoint.display()
        )
    );
    validate_existing(&dashboard).unwrap();
    for (path, mode) in [
        (dashboard.clone(), 0o700),
        (dashboard.join("key"), 0o600),
        (dashboard.join("viewer"), 0o600),
    ] {
        let metadata = fs::symlink_metadata(path).unwrap();
        assert!(!metadata.file_type().is_symlink());
        assert_eq!(metadata.mode() & 0o7777, mode);
    }
    assert_eq!(fs::read_dir(&base).unwrap().count(), 1);
    assert_eq!(fs::read_dir(&sockets).unwrap().count(), 0);
}

#[test]
fn preserves_existing_bytes_without_requiring_private_file_modes() {
    let (_temporary, base, sockets) = fixture();
    initialize_with(&base, &sockets).unwrap();
    let dashboard = base.join("dashboard");
    let key = b"existing key\n\xff";
    let viewer = b"existing viewer\n\xfe";
    fs::write(dashboard.join("key"), key).unwrap();
    fs::write(dashboard.join("viewer"), viewer).unwrap();
    for name in ["key", "viewer"] {
        fs::set_permissions(dashboard.join(name), fs::Permissions::from_mode(0o644)).unwrap();
    }
    initialize_with(&base, &sockets.join("missing")).unwrap();
    assert_eq!(fs::read(dashboard.join("key")).unwrap(), key);
    assert_eq!(fs::read(dashboard.join("viewer")).unwrap(), viewer);
    assert_eq!(fs::read_dir(&base).unwrap().count(), 1);
}

#[test]
fn rejects_incomplete_or_nonprivate_existing_dashboard() {
    for case in 0..10 {
        let (temporary, base, sockets) = fixture();
        let dashboard = base.join("dashboard");
        if case < 7 {
            private_directory(&dashboard).unwrap();
            fs::write(dashboard.join("key"), b"key").unwrap();
            fs::write(dashboard.join("viewer"), b"viewer").unwrap();
            match case {
                0 => fs::remove_file(dashboard.join("key")).unwrap(),
                1 => fs::remove_file(dashboard.join("viewer")).unwrap(),
                2 | 3 => {
                    let name = if case == 2 { "key" } else { "viewer" };
                    let outside = temporary.path.join("outside");
                    fs::write(&outside, b"preserved").unwrap();
                    fs::remove_file(dashboard.join(name)).unwrap();
                    symlink(outside, dashboard.join(name)).unwrap();
                }
                4 => {
                    fs::remove_file(dashboard.join("viewer")).unwrap();
                    private_directory(&dashboard.join("viewer")).unwrap();
                }
                5 | 6 => {
                    let mode = if case == 5 { 0o755 } else { 0o1700 };
                    fs::set_permissions(&dashboard, fs::Permissions::from_mode(mode)).unwrap();
                }
                _ => unreachable!(),
            }
        } else {
            match case {
                7 => fs::write(&dashboard, b"preserved").unwrap(),
                8 => {
                    let real = temporary.path.join("real");
                    private_directory(&real).unwrap();
                    fs::write(real.join("key"), b"key").unwrap();
                    fs::write(real.join("viewer"), b"viewer").unwrap();
                    symlink(real, &dashboard).unwrap();
                }
                9 => symlink(temporary.path.join("missing"), &dashboard).unwrap(),
                _ => unreachable!(),
            }
        }
        let error = initialize_with(&base, &sockets).unwrap_err();
        assert_eq!(error.to_string(), "Existing dashboard incomplete");
        assert!(fs::symlink_metadata(&dashboard).is_ok());
        assert_eq!(fs::read_dir(&base).unwrap().count(), 1);
        assert_eq!(fs::read_dir(&sockets).unwrap().count(), 0);
    }
}

#[test]
fn rejects_existing_dashboard_under_noncanonical_base() {
    let (temporary, base, sockets) = fixture();
    initialize_with(&base, &sockets).unwrap();
    let alias = temporary.path.join("alias");
    symlink(&base, &alias).unwrap();
    let error = initialize_with(&alias, &sockets).unwrap_err();
    assert_eq!(error.to_string(), "Existing dashboard incomplete");
    validate_existing(&base.join("dashboard")).unwrap();
}

#[test]
fn preparation_failure_cleans_only_staging_and_can_be_retried() {
    let (_temporary, base, sockets) = fixture();
    let sentinel = base.join("sentinel");
    fs::write(&sentinel, b"preserved").unwrap();
    assert!(initialize_with(&base, &sockets.join("missing")).is_err());
    assert_eq!(fs::read_dir(&base).unwrap().count(), 1);
    assert_eq!(fs::read(&sentinel).unwrap(), b"preserved");
    assert_eq!(fs::read_dir(&sockets).unwrap().count(), 0);
    initialize_with(&base, &sockets).unwrap();
    assert_eq!(fs::read_dir(&base).unwrap().count(), 2);
}

#[test]
fn exclusive_rename_never_replaces_even_an_empty_destination() {
    let (temporary, _base, _sockets) = fixture();
    let source = temporary.path.join("source");
    let destination = temporary.path.join("destination");
    private_directory(&source).unwrap();
    private_directory(&destination).unwrap();
    fs::write(source.join("payload"), b"source").unwrap();
    assert!(rename_exclusive(&source, &destination).is_err());
    assert_eq!(fs::read(source.join("payload")).unwrap(), b"source");
    assert_eq!(fs::read_dir(&destination).unwrap().count(), 0);
    fs::write(destination.join("payload"), b"destination").unwrap();
    assert!(rename_exclusive(&source, &destination).is_err());
    assert_eq!(
        fs::read(destination.join("payload")).unwrap(),
        b"destination"
    );
    let published = temporary.path.join("published");
    rename_exclusive(&source, &published).unwrap();
    assert!(!source.exists());
    assert_eq!(fs::read(published.join("payload")).unwrap(), b"source");
}
