//! Read-only installation checks. Provider diagnostics use the engine's version-only probe.
use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::process::Command;

/// Prints fixed OK/MISSING lines and returns true only when every item passes.
pub fn check(root: &Path) -> bool {
    let mut all = true;
    let mut report = |label: &str, ok: bool| {
        println!("{label}: {}", if ok { "OK" } else { "MISSING" });
        all &= ok;
    };
    let label = match (std::env::consts::OS, std::env::consts::ARCH) {
        ("linux", "aarch64") => "platform linux-arm64",
        ("linux", "x86_64") => "platform linux-x86_64",
        _ => "platform macos-arm64",
    };
    report(label, crate::supported());
    report(
        "preview script",
        root.join("scripts/ccc_preview.py").is_file(),
    );
    let orchestrator = root.join("target/ccc-build/debug/ccc-orchestrator");
    report("orchestrator", is_exec_file(&orchestrator));
    let dashboard = root.join("target/ccc-shared/ccc_dashboard");
    report("dashboard", is_exec_file(&dashboard));
    report(
        "python3",
        Path::new("/usr/bin/python3")
            .canonicalize()
            .is_ok_and(|p| is_exec_file(&p)),
    );

    for name in ["codex", "claude"] {
        match probe(&orchestrator, name) {
            Ok(version) => println!("{name}: OK ({version})"),
            Err(reason) => {
                println!("{name}: MISSING ({reason})");
                all = false;
            }
        }
    }
    if let Some(home) = std::env::var_os("HOME") {
        let old = Path::new(&home).join(".codex/skills/ccc/SKILL.md");
        if old.is_file()
            && old.canonicalize().ok()
                != root.join(".agents/skills/ccc/SKILL.md").canonicalize().ok()
        {
            println!(
                "Legacy CCC detected in ~/.codex/skills/ccc. Select CCC Wave. No files removed."
            );
        }
    }
    let health = root.join("scripts/wave/board_health.py");
    if health.is_file() {
        let result = Command::new("/usr/bin/python3")
            .args(["-EsB"])
            .arg(health)
            .status();
        if !result.is_ok_and(|status| status.success()) {
            println!("Live Flow: check unavailable");
        }
    } else {
        println!("Live Flow: diagnostics unavailable. Run ccc-wave setup.");
    }
    all
}

fn probe(engine: &Path, name: &str) -> Result<String, &'static str> {
    let result = Command::new(engine)
        .args(["csetup", "cli-version", name])
        .output()
        .map_err(|_| "run ccc-wave setup")?;
    if !result.status.success() {
        return Err(reason(String::from_utf8_lossy(&result.stderr).trim()));
    }
    let stdout = String::from_utf8(result.stdout).map_err(|_| "invalid response")?;
    let value = stdout
        .trim()
        .strip_prefix('"')
        .and_then(|v| v.strip_suffix('"'))
        .ok_or("invalid response")?;
    let (kind, version) = value.split_once(' ').ok_or("invalid version")?;
    if !matches!(kind, "standalone" | "homebrew" | "npm")
        || version.split('.').count() != 3
        || !version.split('.').all(|v| v.parse::<u32>().is_ok())
    {
        return Err("invalid version");
    }
    Ok(value.to_owned())
}

fn reason(code: &str) -> &'static str {
    match code {
        "setup:cli-missing" => "CLI not found. Check PATH and explicit CLI settings",
        "setup:cli-location" => {
            "unsupported installation. Check PATH or CCC_CODEX_BIN / CCC_CLAUDE_BIN"
        }
        "setup:cli-override" => "CLI override must be an absolute path",
        "setup:cli-permissions" => "check CLI permissions and owner",
        "setup:npm-native-missing" => "npm Codex requires the native package for this platform",
        "setup:usage" => "runtime outdated. Run ccc-wave setup",
        _ => "version check failed. Check the provider CLI with --version",
    }
}

/// Regular file (not followed through a symlink) with any execute bit.
fn is_exec_file(p: &Path) -> bool {
    fs::symlink_metadata(p).is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;
    use std::{env, path::PathBuf};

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
    fn provider_diagnostics_do_not_echo_unknown_output() {
        assert!(!reason("unknown /private/path").contains("/private"));
        assert!(reason("setup:npm-native-missing").contains("npm"));
        assert!(reason("setup:cli-missing").contains("PATH"));
    }
}
