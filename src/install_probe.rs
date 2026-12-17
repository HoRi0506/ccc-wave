//! Python compatibility and launch validation for a prepared private build.
use std::fs;
use std::io;
use std::path::Path;
use std::process::{Command, Stdio};

pub(super) fn compatibility() -> io::Result<()> {
    let output = version_command().output()?;
    if output.status.success()
        && compatible(cfg!(target_os = "linux"), &output.stdout, &output.stderr)
    {
        Ok(())
    } else {
        Err(io::Error::other("Unsupported /usr/bin/python3 version"))
    }
}

fn version_command() -> Command {
    let mut command = Command::new("/usr/bin/python3");
    command.args(["-I", "-B", "--version"]);
    command
}

fn compatible(linux: bool, stdout: &[u8], stderr: &[u8]) -> bool {
    let output = if stdout.is_empty() { stderr } else { stdout };
    let minimum = if linux { (3, 10, 0) } else { (3, 9, 0) };
    parse_version(output).is_some_and(|version| version >= minimum)
}

fn parse_version(output: &[u8]) -> Option<(u32, u32, u32)> {
    let line = output.strip_suffix(b"\n").unwrap_or(output);
    let mut rest = line.strip_prefix(b"Python ")?;
    let major = number(&mut rest)?;
    rest = rest.strip_prefix(b".")?;
    let minor = number(&mut rest)?;
    rest = rest.strip_prefix(b".")?;
    let patch = number(&mut rest)?;
    if !rest.is_empty() {
        rest = rest
            .strip_prefix(b"rc")
            .or_else(|| rest.strip_prefix(b"a"))
            .or_else(|| rest.strip_prefix(b"b"))?;
        number(&mut rest)?;
    }
    rest.is_empty().then_some((major, minor, patch))
}

fn number(input: &mut &[u8]) -> Option<u32> {
    let end = input
        .iter()
        .position(|byte| !byte.is_ascii_digit())
        .unwrap_or(input.len());
    let (digits, rest) = input.split_at(end);
    let value = std::str::from_utf8(digits).ok()?.parse().ok()?;
    *input = rest;
    Some(value)
}

pub(super) fn smoke(dest: &Path) -> io::Result<bool> {
    Ok(smoke_command(dest)?.status()?.success())
}

fn smoke_command(dest: &Path) -> io::Result<Command> {
    let scripts = dest.join("scripts");
    if !fs::symlink_metadata(&scripts)?.is_dir() {
        return Err(io::Error::other("Invalid staged scripts directory"));
    }
    let script = scripts.join("ccc_preview.py");
    if !fs::symlink_metadata(&script)?.is_file() {
        return Err(io::Error::other("Invalid staged preview script"));
    }
    let mut command = Command::new("/usr/bin/python3");
    command
        .args(["-E", "-s", "-B"])
        .arg(script)
        .arg("--help")
        .stdout(Stdio::null())
        .stderr(Stdio::inherit());
    Ok(command)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::ffi::OsStr;
    use std::os::unix::fs::{DirBuilderExt, symlink};
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicU64, Ordering};

    fn tmp() -> PathBuf {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        loop {
            let counter = NEXT.fetch_add(1, Ordering::Relaxed);
            let dir = std::env::temp_dir().join(format!(
                "ccc-install-probe-{}-{counter}",
                std::process::id()
            ));
            match fs::DirBuilder::new().mode(0o700).create(&dir) {
                Ok(()) => return fs::canonicalize(dir).unwrap(),
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
                Err(error) => panic!("Cannot create probe test directory: {error}"),
            }
        }
    }

    #[test]
    fn parses_official_release_and_prerelease_versions() {
        for text in [
            "Python 3.10.2",
            "Python 3.10.2\n",
            "Python 3.10.2a1\n",
            "Python 3.10.2b2\n",
            "Python 3.10.2rc12\n",
        ] {
            assert_eq!(parse_version(text.as_bytes()), Some((3, 10, 2)));
        }
        assert_eq!(parse_version(b"Python 12.34.56\n"), Some((12, 34, 56)));
        for text in [
            "",
            "Python 3.10",
            "Python 3.10.2.1",
            "Python 3.10.2 final",
            "Python 3.10.2\n\n",
            "Python 3.10.2\r\n",
            "Python 3.10.2\r",
            " Python 3.10.2",
            "Python +3.10.2",
            "Python 3..2",
            "Python 3.10.2a",
            "Python 3.10.2b-1",
            "Python 3.10.2rc",
            "Python 3.10.2RC1",
            "Python 3.10.2rc1+",
            "Python 4294967296.10.2",
            "Python 3.4294967296.2",
            "Python 3.10.4294967296",
            "Python 3.10.2a4294967296",
            "Python 3.10.2b4294967296",
            "Python 3.10.2rc4294967296",
        ] {
            assert_eq!(parse_version(text.as_bytes()), None, "{text:?}");
        }
        assert_eq!(parse_version(b"Python 3.10.\xff"), None);
    }

    #[test]
    fn compatibility_uses_platform_threshold_and_stdout_precedence() {
        for (version, macos, linux) in [
            ("2.99.99", false, false),
            ("3.8.99", false, false),
            ("3.9.0", true, false),
            ("3.10.0", true, true),
            ("3.10.0a1", true, true),
            ("4.0.0", true, true),
        ] {
            let text = format!("Python {version}\n");
            assert_eq!(compatible(false, text.as_bytes(), b"ignored"), macos);
            assert_eq!(compatible(true, text.as_bytes(), b"ignored"), linux);
            assert_eq!(compatible(false, b"", text.as_bytes()), macos);
            assert_eq!(compatible(true, b"", text.as_bytes()), linux);
        }
        assert!(!compatible(true, b"junk", b"Python 3.10.0\n"));
        assert!(!compatible(true, b"\n", b"Python 3.10.0\n"));
        assert!(!compatible(false, b"", b""));
    }

    #[test]
    fn commands_use_the_real_interpreter_and_expected_arguments() {
        let version = version_command();
        assert_eq!(version.get_program(), OsStr::new("/usr/bin/python3"));
        assert_eq!(
            version.get_args().collect::<Vec<_>>(),
            [OsStr::new("-I"), OsStr::new("-B"), OsStr::new("--version")]
        );
        let dest = tmp();
        fs::create_dir(dest.join("scripts")).unwrap();
        let script = dest.join("scripts/ccc_preview.py");
        fs::write(&script, "").unwrap();
        let smoke = smoke_command(&dest).unwrap();
        assert_eq!(smoke.get_program(), OsStr::new("/usr/bin/python3"));
        assert_eq!(
            smoke.get_args().collect::<Vec<_>>(),
            [
                OsStr::new("-E"),
                OsStr::new("-s"),
                OsStr::new("-B"),
                script.as_os_str(),
                OsStr::new("--help")
            ]
        );
        fs::remove_dir_all(dest).unwrap();
    }

    #[test]
    fn smoke_refuses_missing_nonregular_and_symlink_paths_before_launch() {
        let dest = tmp();
        let scripts = dest.join("scripts");
        let script = scripts.join("ccc_preview.py");
        assert!(smoke(&dest).is_err());
        fs::write(&scripts, "").unwrap();
        assert!(smoke(&dest).is_err());
        fs::remove_file(&scripts).unwrap();
        fs::create_dir(&scripts).unwrap();
        assert!(smoke(&dest).is_err());
        fs::create_dir(&script).unwrap();
        assert!(smoke(&dest).is_err());
        fs::remove_dir(&script).unwrap();
        let real = dest.join("real.py");
        fs::write(&real, "").unwrap();
        symlink(&real, &script).unwrap();
        assert!(smoke(&dest).is_err());
        fs::remove_file(&script).unwrap();
        fs::write(&script, "").unwrap();
        let real_scripts = dest.join("real-scripts");
        fs::rename(&scripts, &real_scripts).unwrap();
        symlink(&real_scripts, &scripts).unwrap();
        assert!(smoke(&dest).is_err());
        fs::remove_dir_all(dest).unwrap();
    }
}
