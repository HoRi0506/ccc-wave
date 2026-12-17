use super::super::install_guard::{self, Guard};
use std::{
    fs, io,
    path::{Path, PathBuf},
};

pub(super) fn run(home: &Path, rollback: bool) -> io::Result<bool> {
    let link = home.join("Library/Application Support/CCC/wave/current");
    match fs::symlink_metadata(link) {
        Ok(metadata) if metadata.file_type().is_symlink() => {}
        Ok(_) => return Err(invalid("CCC version entry must be a symlink")),
        Err(error) if error.kind() == io::ErrorKind::NotFound => {
            return Err(io::Error::other("Run ccc-wave setup first"));
        }
        Err(error) => return Err(error),
    }
    let guard = install_guard::acquire(home)?;
    let current = guard
        .current
        .as_deref()
        .ok_or_else(|| io::Error::other("Run ccc-wave setup first"))?;
    let base = guard
        .root
        .parent()
        .ok_or_else(|| io::Error::other("Invalid runtime root"))?;
    let _current_lease = if rollback {
        None
    } else {
        Some(install_guard::lease(&current.join(".ccc-owned"), false)?)
    };
    let builds = managed_builds(&guard)?;
    verify_links(&guard)?;
    if rollback {
        let previous = guard
            .previous
            .as_deref()
            .ok_or_else(|| io::Error::other("No previous CCC build to roll back to"))?;
        super::viewer_setup::initialize(base)?;
        super::super::activate::publish(
            &guard.root,
            &guard.skills,
            Some(current),
            Some(previous),
            previous,
        )?;
        super::post_install::finish(home, &guard.root, None, false)?;
        return Ok(true);
    }
    if let Some(note) = super::post_install::retire_helper(home, &guard.root)? {
        println!("{note}");
    }
    for name in install_guard::NAMES {
        let expected = guard.root.join("current/.agents/skills").join(name);
        remove_link(&guard.skills.join(name), Some(&expected), true)?;
    }
    remove_link(&guard.root.join("current"), Some(current), false)?;
    remove_link(
        &guard.root.join("previous"),
        guard.previous.as_deref(),
        false,
    )?;
    for (build, id) in builds {
        verify_link(&guard.root.join("current"), None, false)?;
        verify_link(&guard.root.join("previous"), None, false)?;
        if super::build_identity(&guard.root, &build) != Some(id) || !super::owned_marker(&build) {
            return Err(invalid("CCC build identity or marker changed"));
        }
        fs::remove_dir_all(build)?;
    }
    crate::logging::apply_install_value(base, Some("off"), false)?;
    println!("Removed managed builds and skill links. Dashboard data, projects and logs retained.");
    Ok(true)
}

fn invalid(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message)
}

fn managed_builds(guard: &Guard) -> io::Result<Vec<(PathBuf, (u64, u64))>> {
    let mut builds = Vec::new();
    for build in guard.current.iter().chain(guard.previous.iter()) {
        if builds.iter().any(|(path, _)| path == build) {
            continue;
        }
        let id = super::build_identity(&guard.root, build)
            .ok_or_else(|| invalid("Invalid managed CCC build"))?;
        if !super::owned_marker(build) {
            return Err(invalid("Invalid CCC ownership marker"));
        }
        builds.push((build.clone(), id));
    }
    Ok(builds)
}

fn verify_links(guard: &Guard) -> io::Result<()> {
    verify_link(&guard.root.join("current"), guard.current.as_deref(), false)?;
    verify_link(
        &guard.root.join("previous"),
        guard.previous.as_deref(),
        false,
    )?;
    for name in install_guard::NAMES {
        let expected = guard.root.join("current/.agents/skills").join(name);
        verify_link(&guard.skills.join(name), Some(&expected), true)?;
    }
    Ok(())
}

/// Compare literal targets; absent optional skill links are harmless.
fn verify_link(path: &Path, expected: Option<&Path>, missing_ok: bool) -> io::Result<bool> {
    let metadata = match fs::symlink_metadata(path) {
        Ok(metadata) => metadata,
        Err(error) if error.kind() == io::ErrorKind::NotFound => {
            return if expected.is_none() || missing_ok {
                Ok(false)
            } else {
                Err(invalid("CCC managed link disappeared"))
            };
        }
        Err(error) => return Err(error),
    };
    if !metadata.file_type().is_symlink() {
        return Err(invalid("CCC managed link changed"));
    }
    let target = fs::read_link(path)?;
    if expected.is_none_or(|expected| target.as_os_str() != expected.as_os_str()) {
        return Err(invalid("CCC managed link target changed"));
    }
    Ok(true)
}

fn remove_link(path: &Path, expected: Option<&Path>, missing_ok: bool) -> io::Result<()> {
    if verify_link(path, expected, missing_ok)? {
        fs::remove_file(path)?;
    }
    Ok(())
}

#[cfg(test)]
#[path = "maintenance_tests.rs"]
mod tests;
