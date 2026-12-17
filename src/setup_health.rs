//! One bounded local repair pass before a project setup. Keep tools JSON on stdout.
use crate::runtime;
use std::io;
use std::path::Path;
use std::process::Command;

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

pub fn ensure(root: &Path) -> io::Result<bool> {
    if missing(root) {
        eprintln!("CCC: incomplete installation. Restoring the bundled runtime once.");
        if !runtime::restore()? || missing(root) {
            return Err(io::Error::other("CCC repair failed. Check ccc-wave setup."));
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
