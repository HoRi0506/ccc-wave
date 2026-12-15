//! Local readiness diagnostics. Never call a provider or print credentials.
use std::env;
use std::ffi::OsStr;
use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};

const TOOLS: [(&str, &str, &str); 2] = [
    ("codex", "codex", ".codex/packages/standalone/releases"),
    ("claude", "claude", ".local/share/claude/versions"),
];

/// Prints fixed OK/MISSING lines and returns true only when every item passes.
pub fn check(root: &Path) -> bool {
    let mut all = true;
    let mut report = |label: &str, ok: bool| {
        println!("{label}: {}", if ok { "OK" } else { "MISSING" });
        all &= ok;
    };
    let arm_mac = cfg!(all(target_os = "macos", target_arch = "aarch64"));
    report("platform macos-arm64", arm_mac);
    report(
        "preview script",
        root.join("scripts/ccc_preview.py").is_file(),
    );
    let orchestrator = root.join("target/ccc-build/debug/ccc-orchestrator");
    report("orchestrator", is_exec_file(&orchestrator));
    let dashboard = root.join("target/ccc-shared/ccc_dashboard");
    report("dashboard", is_exec_file(&dashboard));
    report("python3", is_exec_file(Path::new("/usr/bin/python3")));
    let home = env::var_os("HOME")
        .map(PathBuf::from)
        .filter(|h| h.is_absolute());
    let path = env::var_os("PATH");
    for (label, name, rel) in TOOLS {
        let ok = home
            .as_deref()
            .is_some_and(|h| tool_ok(h, name, rel, path.as_deref()));
        report(label, ok);
    }
    all
}

/// Regular file (not followed through a symlink) with any execute bit.
fn is_exec_file(p: &Path) -> bool {
    fs::symlink_metadata(p).is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
}

/// True when `target` lies strictly below `base`.
fn within(target: &Path, base: &Path) -> bool {
    target != base && target.starts_with(base)
}

/// Canonical path of the first executable named `name` on `path`.
fn first_in_path(path: &OsStr, name: &str) -> Option<PathBuf> {
    env::split_paths(path)
        .map(|d| d.join(name))
        .find(|c| fs::metadata(c).is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0))
        .and_then(|c| fs::canonicalize(c).ok())
}

fn tool_ok(home: &Path, name: &str, rel: &str, path: Option<&OsStr>) -> bool {
    let link = home.join(".local/bin").join(name);
    let is_link = fs::symlink_metadata(&link).is_ok_and(|m| m.file_type().is_symlink());
    let (Ok(target), Ok(base)) = (fs::canonicalize(&link), fs::canonicalize(home.join(rel))) else {
        return false;
    };
    is_link
        && within(&target, &base)
        && is_exec_file(&target)
        && path
            .and_then(|p| first_in_path(p, name))
            .is_some_and(|first| first == target)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;

    fn tmp(tag: &str) -> PathBuf {
        let d = env::temp_dir().join(format!("ccc-doctor-{}-{tag}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        fs::canonicalize(d).unwrap()
    }

    fn exe(p: &Path, mode: u32) {
        fs::write(p, b"").unwrap();
        fs::set_permissions(p, fs::Permissions::from_mode(mode)).unwrap();
    }

    #[test]
    fn exec_file_requires_regular_and_bit() {
        let d = tmp("exec");
        exe(&d.join("x"), 0o755);
        exe(&d.join("n"), 0o644);
        symlink(d.join("x"), d.join("l")).unwrap();
        assert!(is_exec_file(&d.join("x")));
        assert!(!is_exec_file(&d.join("n")));
        assert!(!is_exec_file(&d.join("l")));
        assert!(!is_exec_file(&d));
        assert!(!is_exec_file(&d.join("absent")));
        fs::remove_dir_all(d).unwrap();
    }

    #[test]
    fn within_requires_strict_child() {
        assert!(within(Path::new("/a/b/c"), Path::new("/a/b")));
        assert!(!within(Path::new("/a/b"), Path::new("/a/b")));
        assert!(!within(Path::new("/a/bc"), Path::new("/a/b")));
        assert!(!within(Path::new("/x/c"), Path::new("/a/b")));
    }

    #[test]
    fn first_in_path_skips_non_exec() {
        let d = tmp("path");
        let (a, b) = (d.join("a"), d.join("b"));
        fs::create_dir_all(&a).unwrap();
        fs::create_dir_all(&b).unwrap();
        exe(&a.join("t"), 0o644);
        exe(&b.join("t"), 0o755);
        let p = env::join_paths([&a, &b]).unwrap();
        assert_eq!(first_in_path(&p, "t"), Some(b.join("t")));
        assert_eq!(first_in_path(&p, "none"), None);
        fs::remove_dir_all(d).unwrap();
    }

    #[test]
    fn tool_resolves_and_matches_path() {
        let h = tmp("tool");
        let rel = ".codex/packages/standalone/releases";
        let ver = h.join(rel).join("1.0");
        let bin = h.join(".local/bin");
        let other = h.join("other");
        for d in [&ver, &bin, &other] {
            fs::create_dir_all(d).unwrap();
        }
        exe(&ver.join("codex"), 0o755);
        exe(&other.join("codex"), 0o755);
        symlink(ver.join("codex"), bin.join("codex")).unwrap();
        assert!(tool_ok(&h, "codex", rel, Some(bin.as_os_str())));
        let shadowed = env::join_paths([&other, &bin]).unwrap();
        assert!(!tool_ok(&h, "codex", rel, Some(&shadowed)));
        assert!(!tool_ok(&h, "codex", rel, None));
        assert!(!tool_ok(&h, "claude", rel, Some(bin.as_os_str())));
        fs::remove_file(bin.join("codex")).unwrap();
        symlink(other.join("codex"), bin.join("codex")).unwrap();
        assert!(!tool_ok(&h, "codex", rel, Some(bin.as_os_str())));
        fs::remove_file(bin.join("codex")).unwrap();
        exe(&bin.join("codex"), 0o755);
        assert!(!tool_ok(&h, "codex", rel, Some(bin.as_os_str())));
        fs::remove_dir_all(h).unwrap();
    }
}
