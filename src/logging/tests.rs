use super::*;

fn strings(items: &[&str]) -> Vec<String> {
    items.iter().map(|s| (*s).to_string()).collect()
}

fn scratch(name: &str) -> (std::path::PathBuf, u32) {
    let tmp = std::env::temp_dir().canonicalize().unwrap();
    let dir = tmp.join(format!("ccc-logging-{}-{name}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir(&dir).unwrap();
    fs::set_permissions(&dir, fs::Permissions::from_mode(0o700)).unwrap();
    let uid = fs::metadata(&dir).unwrap().uid();
    (dir, uid)
}

#[test]
fn parses_modes_and_rejects_other_tails() {
    assert_eq!(parse(&[]), Some(Mode::Status));
    assert_eq!(parse(&strings(&["on"])), Some(Mode::On));
    assert_eq!(parse(&strings(&["off"])), Some(Mode::Off));
    assert_eq!(parse(&strings(&["ON"])), None);
    assert_eq!(parse(&strings(&["on", "x"])), None);
    assert_eq!(
        csetup_mode(&strings(&["csetup", "logging"])),
        Some(Mode::Status)
    );
    assert_eq!(
        csetup_mode(&strings(&["csetup", "logging", "off"])),
        Some(Mode::Off)
    );
    assert_eq!(csetup_mode(&strings(&["csetup", "logging", "bad"])), None);
    assert_eq!(csetup_mode(&strings(&["csetup", "scope"])), None);
    assert_eq!(csetup_mode(&strings(&["ccc", "logging"])), None);
}

#[test]
fn toggles_flag_and_keeps_log() {
    let (dir, uid) = scratch("toggle");
    let flag = dir.join(FLAG);
    fs::write(dir.join(LOG), b"{}\n").unwrap();
    assert!(!configure(&dir, uid, Mode::Status).unwrap());
    assert!(configure(&dir, uid, Mode::On).unwrap());
    assert_eq!(fs::read(&flag).unwrap(), b"on");
    assert_eq!(fs::metadata(&flag).unwrap().mode() & 0o7777, 0o600);
    assert!(configure(&dir, uid, Mode::On).unwrap());
    assert!(configure(&dir, uid, Mode::Status).unwrap());
    assert!(!configure(&dir, uid, Mode::Off).unwrap());
    assert!(!flag.exists());
    assert!(!configure(&dir, uid, Mode::Off).unwrap());
    assert!(dir.join(LOG).is_file());
    fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn invalid_flag_is_off_and_refuses_enable() {
    let (dir, uid) = scratch("invalid");
    let flag = dir.join(FLAG);
    fs::write(&flag, b"on\n").unwrap();
    assert!(!configure(&dir, uid, Mode::Status).unwrap());
    assert!(configure(&dir, uid, Mode::On).is_err());
    assert!(!configure(&dir, uid, Mode::Off).unwrap());
    assert_eq!(fs::read(&flag).unwrap(), b"on\n");
    fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn symlinked_flag_is_not_followed() {
    let (dir, uid) = scratch("symflag");
    let target = dir.join("target");
    fs::write(&target, b"on").unwrap();
    std::os::unix::fs::symlink(&target, dir.join(FLAG)).unwrap();
    assert!(!configure(&dir, uid, Mode::Status).unwrap());
    assert!(configure(&dir, uid, Mode::On).is_err());
    assert!(!configure(&dir, uid, Mode::Off).unwrap());
    assert!(fs::symlink_metadata(dir.join(FLAG)).is_ok());
    fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn rejects_unsafe_directories() {
    let (dir, uid) = scratch("unsafe");
    assert!(configure(&dir, uid.wrapping_add(1), Mode::Status).is_err());
    fs::set_permissions(&dir, fs::Permissions::from_mode(0o755)).unwrap();
    assert!(configure(&dir, uid, Mode::Status).is_err());
    fs::set_permissions(&dir, fs::Permissions::from_mode(0o700)).unwrap();
    let link = dir.with_extension("link");
    let _ = fs::remove_file(&link);
    std::os::unix::fs::symlink(&dir, &link).unwrap();
    assert!(configure(&link, uid, Mode::Status).is_err());
    assert!(configure(&dir.join("missing"), uid, Mode::Status).is_err());
    fs::remove_file(&link).unwrap();
    fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn requires_installed_runtime() {
    let (dir, _) = scratch("guard");
    let error = command(&dir, &dir.join("wave/current"), Mode::Status).unwrap_err();
    assert_eq!(error.to_string(), "Run ccc-wave setup first");
    fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn formats_report() {
    let log = Path::new("/base/diagnostics.jsonl");
    let line = "Local log (4 MiB max): /base/diagnostics.jsonl\n";
    assert_eq!(report(false, log, false), "Diagnostics: off\n");
    assert_eq!(
        report(false, log, true),
        format!("Diagnostics: off\n{line}")
    );
    assert_eq!(report(true, log, false), format!("Diagnostics: on\n{line}"));
}
