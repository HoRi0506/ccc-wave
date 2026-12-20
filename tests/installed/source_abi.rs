use std::collections::{BTreeMap, BTreeSet};
use std::error::Error;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicUsize, Ordering};

#[path = "return_layout.rs"]
mod return_layout;

type AuditResult<T> = Result<T, Box<dyn Error>>;
static NEXT: AtomicUsize = AtomicUsize::new(0);

fn fresh_directory(parent: &Path) -> io::Result<PathBuf> {
    let path = parent.join(format!(
        "binding-source-{}-{}",
        std::process::id(),
        NEXT.fetch_add(1, Ordering::Relaxed)
    ));
    fs::create_dir(&path)?;
    Ok(path)
}

fn signature(name: &str, wire: &str) -> Result<String, String> {
    let (arguments, result) = wire
        .split_once('>')
        .ok_or("missing ABI signature separator")?;
    let arguments = arguments
        .chars()
        .map(|code| match code {
            'i' => Ok("i64"),
            'b' => Ok("*const u8"),
            'p' if name == "ccc_storage_groups" => Ok("*mut i64"),
            'p' => Ok("*const i64"),
            'u' => Ok("*mut u32"),
            'v' => Ok("*mut u8"),
            _ => Err(format!("unsupported ABI argument code: {code:?}")),
        })
        .collect::<Result<Vec<_>, _>>()?;
    let result = match (name, result) {
        (_, "i") => "i64",
        ("ccc_cache_detail", "state,uncached,fresh") => "CacheDetail",
        ("ccc_cost_pair", "actual,baseline") => "CostPair",
        ("ccc_fork_json", "input,cached,output") => "ForkCounts",
        ("ccc_report_pairs", "input,output,cached,written") => "ReportPairs",
        (
            "ccc_cache_triples" | "ccc_sum_batch" | "ccc_provider_usage",
            "input,output,cached,written",
        ) => "BatchCounts",
        _ => return Err(format!("unsupported ABI return for {name}: {result:?}")),
    };
    Ok(format!("({}) -> {result}", arguments.join(", ")))
}

fn copy_tree(
    source: &Path,
    destination: &Path,
    expected: &BTreeMap<String, &str>,
    seen: &mut BTreeSet<String>,
) -> AuditResult<()> {
    for entry in fs::read_dir(source)? {
        let entry = entry?;
        let path = entry.path();
        let kind = fs::symlink_metadata(&path)?.file_type();
        let target = destination.join(entry.file_name());
        if kind.is_symlink() {
            return Err(format!("symbolic link rejected: {}", path.display()).into());
        } else if kind.is_dir() {
            fs::create_dir(&target)?;
            copy_tree(&path, &target, expected, seen)?;
        } else if !kind.is_file() {
            return Err(format!("nonregular source entry: {}", path.display()).into());
        } else if path.extension().is_some_and(|extension| extension == "rs") {
            let mut text = fs::read_to_string(&path)?;
            let mut probes = String::new();
            let mut layouts = BTreeMap::new();
            for line in text.lines() {
                let line = line.trim_start();
                let declaration = line
                    .strip_prefix("pub extern \"C\" fn ")
                    .or_else(|| line.strip_prefix("pub unsafe extern \"C\" fn "))
                    .filter(|value| value.starts_with("ccc_"));
                let Some(declaration) = declaration else {
                    continue;
                };
                let (name, _) = declaration
                    .split_once('(')
                    .ok_or("missing '(' in declaration")?;
                let name = name.trim_end();
                let wire = expected
                    .get(name)
                    .ok_or_else(|| format!("unregistered source declaration: {name}"))?;
                if !seen.insert(name.to_owned()) {
                    return Err(format!("duplicate source declaration: {name}").into());
                }
                let rendered = signature(name, wire)?;
                let probe = format!("\nconst _: unsafe extern \"C\" fn{rendered} = {name};\n");
                probes.push_str(&probe);
                if let Some((layout, probe)) = return_layout::probe_for(&rendered, wire)? {
                    layouts.insert(layout, probe);
                }
            }
            text.push_str(&probes);
            for probe in layouts.values() {
                text.push_str(probe);
            }
            fs::write(target, text)?;
        }
    }
    Ok(())
}

fn audit(project: &Path, temporary: &Path) -> AuditResult<()> {
    let source = project.join("src");
    if !fs::symlink_metadata(&source)?.file_type().is_dir() {
        return Err("source root must be an ordinary directory".into());
    }
    let source = source.canonicalize()?;
    let temporary = temporary.canonicalize()?;
    if !temporary.is_dir() || temporary.starts_with(&source) {
        return Err("temporary directory must be outside the source tree".into());
    }
    let copy = fresh_directory(&temporary)?;
    let expected = crate::signatures::expected();
    let mut seen = BTreeSet::new();
    copy_tree(&source, &copy, &expected, &mut seen)?;
    for name in expected.keys() {
        if !seen.contains(name) {
            return Err(format!("missing source declarations: {name}").into());
        }
    }
    let output = Command::new("rustc")
        .args([
            "--edition=2024",
            "--crate-type=lib",
            "--emit=metadata",
            "--out-dir",
        ])
        .arg(&temporary)
        .arg(copy.join("lib.rs"))
        .output()?;
    if !output.status.success() {
        return Err(format!(
            "rustc failed ({})\nstdout:\n{}\nstderr:\n{}",
            output.status,
            String::from_utf8_lossy(&output.stdout),
            String::from_utf8_lossy(&output.stderr)
        )
        .into());
    }
    Ok(())
}

pub(super) fn check(project: &Path, temporary: &Path) -> Result<(), String> {
    audit(project, temporary).map_err(|error| format!("source ABI check: {error}"))
}

#[cfg(test)]
#[path = "source_abi_tests.rs"]
mod tests;

#[cfg(test)]
#[path = "source_mutations.rs"]
mod source_mutations;
