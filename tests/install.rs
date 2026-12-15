//! Black-box regression test for an isolated Apple Silicon install.
#![cfg(all(target_os = "macos", target_arch = "aarch64"))]

use std::{
    fs, io,
    os::unix::fs::{DirBuilderExt, PermissionsExt},
    path::{Path, PathBuf},
    process::{Command, Output},
};

const SKILLS: [&str; 6] = ["ccc", "ccc-b-prepare", "csetup", "cready", "crdy", "cgo"];
const CHILD_PATH: &str = "/usr/bin:/bin";

struct TempDir(PathBuf);

impl TempDir {
    fn new() -> Self {
        let output = Command::new("/usr/bin/mktemp")
            .env_clear()
            .env("PATH", CHILD_PATH)
            .arg("-d")
            .output()
            .expect("could not run mktemp");
        assert!(output.status.success(), "mktemp failed");
        let stdout = String::from_utf8(output.stdout).expect("invalid mktemp output");
        let mut directory = Self(PathBuf::from(stdout.trim()));
        directory.0 =
            fs::canonicalize(&directory.0).expect("could not canonicalize temp directory");
        directory
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn run_cli(home: &Path, args: &[&str]) -> Output {
    let output = Command::new(env!("CARGO_BIN_EXE_ccc-wave"))
        .env_clear()
        .env("PATH", CHILD_PATH)
        .env("HOME", home)
        .args(args)
        .output()
        .expect("could not run development CLI");
    assert!(output.status.success(), "development CLI command failed");
    output
}

fn assert_diagnostics(output: Output, expected: &str) {
    let stdout = String::from_utf8(output.stdout).expect("invalid CLI stdout");
    assert!(stdout.lines().any(|line| line == expected));
}

#[test]
fn isolated_install_lifecycle() {
    let directory = TempDir::new();
    let home = directory.0.join("test home");
    fs::DirBuilder::new()
        .mode(0o700)
        .create(&home)
        .expect("could not create test home");
    fs::set_permissions(&home, fs::Permissions::from_mode(0o700))
        .expect("could not set test home permissions");

    assert_diagnostics(run_cli(&home, &["setup"]), "Diagnostics: off");
    let skills = home.join(".agents/skills");
    for skill in SKILLS {
        assert!(skills.join(skill).join("SKILL.md").is_file());
    }

    run_cli(&home, &["setup", "--logging", "on"]);
    assert_diagnostics(run_cli(&home, &["logs"]), "Diagnostics: on");

    run_cli(&home, &["uninstall"]);
    for skill in SKILLS {
        assert!(matches!(
            fs::symlink_metadata(skills.join(skill)),
            Err(error) if error.kind() == io::ErrorKind::NotFound
        ));
    }
}
