//! One bounded local repair pass before a project setup. Keep tools JSON on stdout.
use crate::runtime;
use std::io;
use std::path::Path;
use std::process::{Command, Stdio};

fn missing(root: &Path) -> bool {
    [
        "scripts/ccc_preview.py",
        "scripts/dashboard.py",
        "scripts/wave/session_control.py",
        "scripts/wave/session_listing.py",
        "scripts/wave/presence.py",
        "scripts/wave/setup_health.py",
        "scripts/wave/connection_action.py",
        "scripts/wave/board_health.py",
        "target/ccc-build/debug/ccc-orchestrator",
        "target/ccc-shared/ccc_dashboard",
    ]
    .iter()
    .any(|name| !root.join(name).is_file())
}

fn engine_ok(root: &Path) -> bool {
    let wave = root.join("scripts/wave");
    if !wave.join("native_metrics.py").is_file() {
        return false;
    }
    const PROBE: &str = r#"import sys
sys.path.insert(0, sys.argv[1])
import native_metrics
funcs = native_metrics._open() or {}
required = ('ccc_queue_drive', 'ccc_queue_journal', 'ccc_child_lease', 'ccc_retry_plan')
sys.exit(0 if type(funcs) is dict and all(callable(funcs.get(name)) for name in required) else 1)
"#;
    match Command::new("/usr/bin/python3")
        .args(["-I", "-B", "-c", PROBE])
        .arg(wave)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
    {
        Ok(status) => status.success(),
        Err(error) => {
            eprintln!("CCC: Rust queue engine probe failed: {error}. Run ccc-wave setup.");
            false
        }
    }
}

pub fn ensure(root: &Path) -> io::Result<bool> {
    let runtime_missing = missing(root);
    let engine_ready = engine_ok(root);
    if runtime_missing || !engine_ready {
        if runtime_missing {
            eprintln!("CCC: incomplete installation. Restoring the bundled runtime once.");
        }
        if !engine_ready {
            eprintln!(
                "CCC: Rust queue engine missing or incompatible. Restoring the bundled runtime once."
            );
        }
        let restored = runtime::restore().map_err(|error| {
            io::Error::new(
                error.kind(),
                format!("CCC repair failed: {error}. Run ccc-wave setup."),
            )
        })?;
        let runtime_still_missing = missing(root);
        let engine_ready = engine_ok(root);
        if !restored || runtime_still_missing || !engine_ready {
            return Err(io::Error::other("CCC repair failed. Run ccc-wave setup."));
        }
    }
    let doctor = Command::new(std::env::current_exe()?)
        .arg("doctor")
        .output()?;
    eprint!("{}", String::from_utf8_lossy(&doctor.stdout));
    let health = Command::new("/usr/bin/python3")
        .args(["-EsB"])
        .arg(root.join("scripts/wave/setup_health.py"))
        .status()?;
    let ok = doctor.status.success() && health.success();
    if !ok {
        eprintln!("CCC anchor: setup incomplete. Resolve the checks above, then retry csetup.");
    }
    Ok(ok)
}

#[cfg(test)]
#[path = "engine_checks.rs"]
mod engine_checks;
