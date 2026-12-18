use std::fmt::Display;
use std::io::{self, ErrorKind};
use std::os::unix::fs::symlink;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::{fs, process};

use super::install_guard::NAMES;

static SEQ: AtomicU64 = AtomicU64::new(0);

/// Links skills, records `previous`, switches `current`; compensates precommit failures.
///
/// Preconditions: the caller holds the exclusive install lock and the distinct
/// `previous` marker lock for the whole call, and `root` and `skills` are private
/// directories shared only by cooperating installers. `current`, `previous` and
/// `dest` have already been validated by the caller as literal absolute canonical
/// direct `build-*` targets (or `None`).
///
/// Limits: every link is rechecked by its literal target bytes before it is
/// replaced by an atomic rename of a staged link. The recheck and the rename are
/// separate steps, so this is not a compare-and-swap and does not defend against
/// a hostile process running as the same user. Rollback only undoes skill links
/// created by this call and a `previous` change it made; preexisting entries are
/// left untouched.
pub(super) fn publish(
    root: &Path,
    skills: &Path,
    current: Option<&Path>,
    previous: Option<&Path>,
    dest: &Path,
) -> io::Result<()> {
    let mut created = Vec::new();
    let mut prev_changed = false;
    let result = link_skills(root, skills, &mut created)
        .and_then(|()| switch(root, current, previous, dest, &mut prev_changed));
    let Err(err) = result else { return Ok(()) };
    let mut failures = Vec::new();
    if let (true, Some(cur)) = (prev_changed, current) {
        let link = root.join("previous");
        let undo = match previous {
            Some(p) => replace(&link, cur, p),
            None => expect_link(&link, cur).and_then(|()| fs::remove_file(&link)),
        };
        if let Err(e) = undo {
            failures.push(format!("previous: {e}"));
        }
    }
    for (path, target) in created.iter().rev() {
        if let Err(e) = expect_link(path, target).and_then(|()| fs::remove_file(path)) {
            failures.push(format!("{}: {e}", path.display()));
        }
    }
    let msg = failures
        .iter()
        .fold(err.to_string(), |m, f| format!("{m}; rollback failed: {f}"));
    Err(io::Error::new(err.kind(), msg))
}

/// Requires `link` to be a symlink whose literal target bytes equal `expected`.
fn expect_link(link: &Path, expected: &Path) -> io::Result<()> {
    match fs::read_link(link) {
        Ok(found) if found.as_os_str() == expected.as_os_str() => Ok(()),
        Ok(found) => Err(conflict(link, format!("symlink to {}", found.display()))),
        Err(e) => Err(e),
    }
}

fn link_skills(
    root: &Path,
    skills: &Path,
    created: &mut Vec<(PathBuf, PathBuf)>,
) -> io::Result<()> {
    fs::create_dir_all(skills)?;
    let mut missing = Vec::new();
    for name in NAMES {
        let path = skills.join(name);
        let target = root.join("current/.agents/skills").join(name);
        match fs::symlink_metadata(&path) {
            Err(e) if e.kind() == ErrorKind::NotFound => missing.push((path, target)),
            Err(e) => return Err(e),
            Ok(meta) if meta.file_type().is_symlink() => expect_link(&path, &target)?,
            Ok(_) => return Err(conflict(&path, "non-symlink entry")),
        }
    }
    for (path, target) in missing {
        symlink(&target, &path)?;
        created.push((path, target));
    }
    Ok(())
}

fn switch(
    root: &Path,
    current: Option<&Path>,
    previous: Option<&Path>,
    dest: &Path,
    prev_changed: &mut bool,
) -> io::Result<()> {
    let prev_link = root.join("previous");
    if let Some(cur) = current {
        let same = previous.is_some_and(|p| p.as_os_str() == cur.as_os_str());
        match previous {
            Some(_) if same => expect_link(&prev_link, cur)?,
            Some(p) => replace(&prev_link, p, cur)?,
            None => symlink(cur, &prev_link)?,
        }
        *prev_changed = !same;
    }
    let cur_link = root.join("current");
    hook("before_current", &cur_link)?;
    match current {
        Some(c) => replace(&cur_link, c, dest),
        None => symlink(dest, &cur_link),
    }
}

fn replace(link: &Path, expected: &Path, new: &Path) -> io::Result<()> {
    let tmp = stage(link, new)?;
    let result = hook("staged", link)
        .and_then(|()| expect_link(link, expected))
        .and_then(|()| fs::rename(&tmp, link));
    let Err(err) = result else { return Ok(()) };
    match fs::remove_file(&tmp) {
        Ok(()) => Err(err),
        Err(e) => {
            let msg = format!(
                "{err}; temporary link {} cleanup failed: {e}",
                tmp.display()
            );
            Err(io::Error::new(err.kind(), msg))
        }
    }
}

fn stage(link: &Path, target: &Path) -> io::Result<PathBuf> {
    let mut name = link.as_os_str().to_owned();
    name.push(format!(
        ".ccc-tmp-{}-{}",
        process::id(),
        SEQ.fetch_add(1, Ordering::Relaxed)
    ));
    symlink(target, &name)?;
    Ok(name.into())
}

fn conflict(path: &Path, found: impl Display) -> io::Error {
    let msg = format!("{} has unexpected entry: {found}", path.display());
    io::Error::new(ErrorKind::AlreadyExists, msg)
}

fn hook(point: &str, path: &Path) -> io::Result<()> {
    #[cfg(test)]
    tests::HOOK.with(|h| h.borrow().as_ref().map_or(Ok(()), |f| f(point, path)))?;
    let _ = (point, path);
    Ok(())
}

#[cfg(test)]
#[path = "activate_tests.rs"]
mod tests;
