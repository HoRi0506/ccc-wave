use std::collections::BTreeSet;
use std::fs;
use std::path::Path;
use std::process::Command;

fn walk_sources(root: &Path, path: &Path, sources: &mut BTreeSet<String>) -> Result<(), String> {
    let relative = path
        .strip_prefix(root)
        .map_err(|error| error.to_string())?
        .to_str()
        .ok_or_else(|| format!("non-UTF-8 source path: {}", path.display()))?
        .replace(std::path::MAIN_SEPARATOR, "/");
    let metadata = fs::symlink_metadata(path)
        .map_err(|error| format!("cannot inspect {}: {error}", path.display()))?;
    if metadata.file_type().is_symlink() {
        return Err(format!("symlink is forbidden in sources: {relative}"));
    }
    if metadata.is_dir() {
        let entries =
            fs::read_dir(path).map_err(|error| format!("cannot read {relative}: {error}"))?;
        for entry in entries {
            let entry = entry.map_err(|error| format!("cannot read {relative}: {error}"))?;
            walk_sources(root, &entry.path(), sources)?;
        }
    } else if metadata.is_file() && relative.ends_with(".rs") {
        sources.insert(relative);
    }
    Ok(())
}

fn compare_sources(
    repository: &BTreeSet<String>,
    packaged: &BTreeSet<String>,
) -> Result<(), String> {
    if repository.is_empty() {
        return Err("repository src contains no regular Rust source files".into());
    }
    let missing: Vec<_> = repository.difference(packaged).collect();
    let extra: Vec<_> = packaged.difference(repository).collect();
    if missing.is_empty() && extra.is_empty() {
        Ok(())
    } else {
        Err(format!(
            "packaged Rust sources differ; missing: {missing:?}; extra: {extra:?}"
        ))
    }
}

#[test]
fn packaged_rust_sources_match_repository() -> Result<(), String> {
    let root = Path::new(env!("CARGO_MANIFEST_DIR"));
    let mut repository = BTreeSet::new();
    walk_sources(root, &root.join("src"), &mut repository)?;
    if repository.is_empty() {
        return Err("repository src contains no regular Rust source files".into());
    }

    let output = Command::new(env!("CARGO"))
        .current_dir(root)
        .args(["package", "--list", "--offline", "--allow-dirty"])
        .output()
        .map_err(|error| format!("cannot run cargo package --list: {error}"))?;
    let stdout = String::from_utf8(output.stdout)
        .map_err(|error| format!("cargo package stdout is not UTF-8: {error}"))?;
    let stderr = String::from_utf8(output.stderr)
        .map_err(|error| format!("cargo package stderr is not UTF-8: {error}"))?;
    if !output.status.success() {
        return Err(format!(
            "cargo package --list failed ({}):\nstdout:\n{stdout}\nstderr:\n{stderr}",
            output.status
        ));
    }
    let packaged = stdout
        .lines()
        .filter(|path| path.starts_with("src/"))
        .map(str::to_owned)
        .collect();
    compare_sources(&repository, &packaged)
}

fn paths(items: &[&str]) -> BTreeSet<String> {
    items.iter().map(|path| (*path).to_owned()).collect()
}

#[test]
fn detects_missing_nested_source_despite_main() {
    let repository = paths(&["src/main.rs", "src/logging/tests.rs"]);
    let packaged = paths(&["src/main.rs"]);
    let error = compare_sources(&repository, &packaged).unwrap_err();
    assert!(error.contains("missing: [\"src/logging/tests.rs\"]"));
    assert!(error.contains("extra: []"));
}

#[test]
fn detects_extra_packaged_source() {
    let repository = paths(&["src/main.rs"]);
    let packaged = paths(&["src/main.rs", "src/obsolete.rs"]);
    let error = compare_sources(&repository, &packaged).unwrap_err();
    assert!(error.contains("missing: []"));
    assert!(error.contains("extra: [\"src/obsolete.rs\"]"));
}

#[test]
fn accepts_matching_sources_at_mixed_depths() {
    let sources = paths(&[
        "src/main.rs",
        "src/logging/mod.rs",
        "src/logging/tests.rs",
        "src/logging/format/json.rs",
    ]);
    assert_eq!(compare_sources(&sources, &sources), Ok(()));
}

#[test]
fn rejects_empty_source_sets() {
    assert!(compare_sources(&BTreeSet::new(), &BTreeSet::new()).is_err());
}
