use std::fs;
use std::io;
use std::path::Path;
use std::process::{Command, Stdio};

fn invalid() -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, "invalid package contents")
}

pub(super) fn verify(stage: &Path) -> io::Result<()> {
    let payload = stage.join("payload");
    if !fs::symlink_metadata(&payload)?.is_dir() {
        return Err(invalid());
    }
    let manifest = stage.join("manifest.json");
    if !fs::symlink_metadata(&manifest)?.is_file() {
        return Err(invalid());
    }
    let mut paths = Vec::new();
    collect(&payload, "", &mut paths)?;
    paths.sort_unstable();
    let expected = canonical_manifest(&payload, &paths)?;
    if fs::read(manifest)? != expected {
        return Err(invalid());
    }
    Ok(())
}

fn collect(directory: &Path, prefix: &str, paths: &mut Vec<String>) -> io::Result<()> {
    let mut populated = false;
    for entry in fs::read_dir(directory)? {
        let entry = entry?;
        let name = entry.file_name();
        let name = name.to_str().ok_or_else(invalid)?;
        if name.is_empty()
            || matches!(name, "." | "..")
            || !name
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'+' | b'-'))
        {
            return Err(invalid());
        }
        let relative = if prefix.is_empty() {
            name.to_owned()
        } else {
            format!("{prefix}/{name}")
        };
        let path = entry.path();
        let metadata = fs::symlink_metadata(&path)?;
        if metadata.is_file() {
            paths.push(relative);
        } else if metadata.is_dir() {
            collect(&path, &relative, paths)?;
        } else {
            return Err(invalid());
        }
        populated = true;
    }
    if !populated {
        return Err(invalid());
    }
    Ok(())
}

fn canonical_manifest(payload: &Path, paths: &[String]) -> io::Result<Vec<u8>> {
    let mut manifest = String::from("{");
    for batch in paths.chunks(64) {
        let mut command = if cfg!(target_os = "macos") {
            let mut command = Command::new("/usr/bin/shasum");
            command.args(["-a", "256", "-b"]);
            command
        } else {
            let mut command = Command::new("/usr/bin/sha256sum");
            command.arg("-b");
            command
        };
        command
            .current_dir(payload)
            .env_clear()
            .stdin(Stdio::null())
            .stderr(Stdio::null());
        for path in batch {
            command.arg(format!("./{path}"));
        }
        let output = command.output()?;
        if !output.status.success() {
            return Err(io::Error::other("package hashing failed"));
        }
        let stdout = String::from_utf8(output.stdout).map_err(|_| invalid())?;
        let mut lines = stdout.split_inclusive('\n');
        for path in batch {
            let suffix = format!(" *./{path}\n");
            let digest = lines
                .next()
                .and_then(|line| line.strip_suffix(&suffix))
                .ok_or_else(invalid)?;
            if digest.len() != 64
                || !digest
                    .bytes()
                    .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
            {
                return Err(invalid());
            }
            if manifest.len() > 1 {
                manifest.push_str(", ");
            }
            manifest.push_str(&format!("\"{path}\": \"{digest}\""));
        }
        if lines.next().is_some() {
            return Err(invalid());
        }
    }
    manifest.push('}');
    Ok(manifest.into_bytes())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicU64, Ordering};
    use std::time::{SystemTime, UNIX_EPOCH};

    static NEXT: AtomicU64 = AtomicU64::new(0);
    const MANIFEST: &str = concat!(
        "{\"a\": \"",
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        "\", \"nested/b\": \"",
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        "\"}"
    );

    struct Fixture(PathBuf);

    impl Fixture {
        fn new() -> Self {
            let timestamp = SystemTime::now().duration_since(UNIX_EPOCH).unwrap();
            let root = std::env::temp_dir().join(format!(
                "ccc-manifest-{}-{}-{}",
                std::process::id(),
                timestamp.as_nanos(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            fs::create_dir(&root).unwrap();
            fs::create_dir_all(root.join("payload/nested")).unwrap();
            fs::write(root.join("payload/a"), b"abc").unwrap();
            fs::write(root.join("payload/nested/b"), b"").unwrap();
            fs::write(root.join("manifest.json"), MANIFEST).unwrap();
            Self(root)
        }
    }

    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn valid_fixture() {
        let fixture = Fixture::new();
        verify(&fixture.0).unwrap();
    }

    #[test]
    fn changed_file() {
        let fixture = Fixture::new();
        fs::write(fixture.0.join("payload/a"), b"abd").unwrap();
        assert!(verify(&fixture.0).is_err());
    }

    #[test]
    fn extra_file() {
        let fixture = Fixture::new();
        fs::write(fixture.0.join("payload/extra"), b"abc").unwrap();
        assert!(verify(&fixture.0).is_err());
    }

    #[test]
    fn missing_file() {
        let fixture = Fixture::new();
        fs::remove_file(fixture.0.join("payload/a")).unwrap();
        assert!(verify(&fixture.0).is_err());
    }

    #[test]
    fn empty_subdirectory() {
        let fixture = Fixture::new();
        fs::create_dir(fixture.0.join("payload/empty")).unwrap();
        assert!(verify(&fixture.0).is_err());
    }

    #[test]
    fn empty_payload() {
        let fixture = Fixture::new();
        fs::remove_dir_all(fixture.0.join("payload")).unwrap();
        fs::create_dir(fixture.0.join("payload")).unwrap();
        fs::write(fixture.0.join("manifest.json"), b"{}").unwrap();
        assert!(verify(&fixture.0).is_err());
    }

    #[test]
    fn manifest_requires_exact_bytes() {
        let fixture = Fixture::new();
        fs::write(fixture.0.join("manifest.json"), format!("{MANIFEST}\n")).unwrap();
        assert!(verify(&fixture.0).is_err());
    }

    #[cfg(unix)]
    #[test]
    fn payload_root_symlink_with_valid_contents() {
        let fixture = Fixture::new();
        verify(&fixture.0).unwrap();
        fs::rename(fixture.0.join("payload"), fixture.0.join("real")).unwrap();
        std::os::unix::fs::symlink("real", fixture.0.join("payload")).unwrap();
        assert!(verify(&fixture.0).is_err());
    }

    #[cfg(unix)]
    #[test]
    fn file_symlink() {
        let fixture = Fixture::new();
        fs::write(fixture.0.join("source"), b"abc").unwrap();
        fs::remove_file(fixture.0.join("payload/a")).unwrap();
        std::os::unix::fs::symlink("../source", fixture.0.join("payload/a")).unwrap();
        assert!(verify(&fixture.0).is_err());
    }
}
