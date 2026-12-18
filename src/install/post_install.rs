use std::fs;
use std::io;
use std::path::Path;

const HELPER: &str = ".agents/skills/ccc-b-prepare";
const MANAGED_HELPER: &str = "current/.agents/skills/ccc-b-prepare";
const CODEX_SKILL: &str = ".codex/skills/ccc/SKILL.md";
const AGENTS_SKILL: &str = ".agents/skills/ccc/SKILL.md";
const UNMANAGED: &str = "Unmanaged ccc-b-prepare preserved. Select CCC Wave.";
const OTHER_SKILL: &str = "Another CCC skill is present. Select CCC Wave. No other skills removed.";
const READY: &str = "Ready. Restart Codex, use $ccc for research or $csetup in a project.";

pub(super) fn finish(home: &Path, root: &Path, value: Option<&str>, quiet: bool) -> io::Result<()> {
    if let Some(note) = retire_helper(home, root)? {
        say(quiet, note);
    }
    if let Some(note) = other_skill_note(home) {
        say(quiet, note);
    }
    let base = root
        .parent()
        .ok_or_else(|| io::Error::other("Install root has no parent"))?;
    crate::logging::apply_install_value(base, value, quiet)?;
    say(quiet, READY);
    Ok(())
}

fn say(quiet: bool, line: &str) {
    if !quiet {
        println!("{line}");
    }
}

/// Removes the legacy helper link only when it is our exact managed symlink.
pub(super) fn retire_helper(home: &Path, root: &Path) -> io::Result<Option<&'static str>> {
    let link = home.join(HELPER);
    let meta = match fs::symlink_metadata(&link) {
        Ok(meta) => meta,
        Err(err) if err.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(err) => return Err(err),
    };
    let expected = root.join(MANAGED_HELPER);
    let managed = meta.file_type().is_symlink()
        && fs::read_link(&link).is_ok_and(|target| target.as_os_str() == expected.as_os_str());
    if managed {
        fs::remove_file(&link)?;
        Ok(None)
    } else {
        Ok(Some(UNMANAGED))
    }
}

fn other_skill_note(home: &Path) -> Option<&'static str> {
    let codex = home.join(CODEX_SKILL);
    if !codex.is_file() {
        return None;
    }
    let agents = home.join(AGENTS_SKILL).canonicalize().ok();
    (codex.canonicalize().ok() != agents).then_some(OTHER_SKILL)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;
    use std::path::PathBuf;

    struct TempHome(PathBuf);

    impl TempHome {
        fn new(name: &str) -> Self {
            let dir = std::env::temp_dir()
                .join(format!("ccc-post-install-{}-{name}", std::process::id()));
            let _ = fs::remove_dir_all(&dir);
            fs::create_dir_all(dir.join(".agents/skills")).unwrap();
            Self(dir)
        }

        fn root(&self) -> PathBuf {
            self.0.join("Library/Application Support/CCC/wave")
        }
    }

    impl Drop for TempHome {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    fn write(path: &Path) {
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, "skill").unwrap();
    }

    #[test]
    fn absent_helper_is_quiet() {
        let home = TempHome::new("absent");
        assert_eq!(retire_helper(&home.0, &home.root()).unwrap(), None);
    }

    #[test]
    fn managed_dangling_helper_is_removed() {
        let home = TempHome::new("managed");
        let link = home.0.join(HELPER);
        symlink(home.root().join(MANAGED_HELPER), &link).unwrap();
        assert_eq!(retire_helper(&home.0, &home.root()).unwrap(), None);
        assert!(fs::symlink_metadata(&link).is_err());
    }

    #[test]
    fn unrelated_dangling_link_is_preserved() {
        let home = TempHome::new("unrelated");
        let link = home.0.join(HELPER);
        symlink(home.0.join("elsewhere"), &link).unwrap();
        assert_eq!(
            retire_helper(&home.0, &home.root()).unwrap(),
            Some(UNMANAGED)
        );
        assert!(fs::symlink_metadata(&link).is_ok());
    }

    #[test]
    fn non_literal_target_is_preserved() {
        let home = TempHome::new("literal");
        let link = home.0.join(HELPER);
        let target = format!("{}/", home.root().join(MANAGED_HELPER).display());
        symlink(target, &link).unwrap();
        assert_eq!(
            retire_helper(&home.0, &home.root()).unwrap(),
            Some(UNMANAGED)
        );
        assert!(fs::symlink_metadata(&link).is_ok());
    }

    #[test]
    fn real_directory_is_preserved() {
        let home = TempHome::new("dir");
        let link = home.0.join(HELPER);
        fs::create_dir_all(&link).unwrap();
        assert_eq!(
            retire_helper(&home.0, &home.root()).unwrap(),
            Some(UNMANAGED)
        );
        assert!(link.is_dir());
    }

    #[test]
    fn no_codex_skill_means_no_note() {
        let home = TempHome::new("no-codex");
        write(&home.0.join(AGENTS_SKILL));
        assert_eq!(other_skill_note(&home.0), None);
    }

    #[test]
    fn distinct_codex_skill_is_reported() {
        let home = TempHome::new("distinct");
        write(&home.0.join(CODEX_SKILL));
        assert_eq!(other_skill_note(&home.0), Some(OTHER_SKILL));
        write(&home.0.join(AGENTS_SKILL));
        assert_eq!(other_skill_note(&home.0), Some(OTHER_SKILL));
    }

    #[test]
    fn shared_skill_is_not_reported() {
        let home = TempHome::new("shared");
        let agents = home.0.join(AGENTS_SKILL);
        write(&agents);
        let codex = home.0.join(CODEX_SKILL);
        fs::create_dir_all(codex.parent().unwrap()).unwrap();
        symlink(&agents, &codex).unwrap();
        assert_eq!(other_skill_note(&home.0), None);
    }
}
