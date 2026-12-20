use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

const NAMES: [&str; 4] = [
    "ccc_reply_body",
    "ccc_reply_diagnostic",
    "ccc_reply_boundary",
    "ccc_reply_thread",
];

fn expected() -> BTreeSet<String> {
    NAMES.into_iter().map(str::to_owned).collect()
}

fn words(source: &str) -> Vec<&str> {
    source
        .split(|c: char| !(c.is_ascii_alphanumeric() || c == '_' || c == '"'))
        .filter(|word| !word.is_empty())
        .collect()
}

// Source convention check, not a parser: strip // comments and allow whitespace.
// Strings and block comments are not parsed; declarations in them can match,
// and // inside strings is treated as a comment delimiter.
fn exports(source: &str) -> BTreeSet<String> {
    let code = source
        .lines()
        .map(|line| line.split_once("//").map_or(line, |(code, _)| code))
        .collect::<Vec<_>>()
        .join("\n");
    let tokens = words(&code);
    let mut names = BTreeSet::new();
    for index in 0..tokens.len() {
        if tokens[index] != "pub" {
            continue;
        }
        let tail = &tokens[index + 1..];
        let tail = tail.strip_prefix(&["unsafe"]).unwrap_or(tail);
        if let ["extern", "\"C\"", "fn", name, ..] = tail
            && name.starts_with("ccc_reply_")
        {
            names.insert((*name).to_owned());
        }
    }
    names
}

fn mappings(source: &str) -> Result<BTreeSet<String>, String> {
    let mut names = BTreeSet::new();
    for (index, line) in source.lines().enumerate() {
        if !line.trim_start().starts_with('(') {
            continue;
        }
        let row = words(line);
        let Some(quoted) = row.first().filter(|s| s.starts_with("\"ccc_reply_")) else {
            continue;
        };
        let name = quoted.trim_matches('"');
        let suffix = name.trim_start_matches("ccc_reply_");
        if !NAMES.contains(&name)
            || row.len() != 3
            || row[1] != "baseline"
            || row[2] != format!("has_{suffix}")
        {
            return Err(format!(
                "invalid reply mapping at Python line {}",
                index + 1
            ));
        }
        if !names.insert(name.to_owned()) {
            return Err(format!("duplicate Python reply mapping: {name}"));
        }
    }
    Ok(names)
}

fn check(
    src_exists: bool,
    code_exists: bool,
    tests_exists: bool,
    package: bool,
    names: &BTreeSet<String>,
    prior: Option<&str>,
) -> Result<(), String> {
    if !src_exists {
        return Err("missing root/src directory".into());
    }
    if names != &expected() {
        return Err(format!(
            "Rust reply exports differ from known names: {names:?}"
        ));
    }
    match (code_exists, tests_exists) {
        (false, false) if package => return Ok(()), // Cargo.toml.orig marks a package.
        (false, false) => {
            return Err("no root/wave/usage, root/tests or Cargo.toml.orig".into());
        }
        (true, true) => {}
        _ => return Err("repository requires both root/wave/usage and root/tests".into()),
    }
    let rows = mappings(prior.ok_or("missing tests/installed/prior_metrics.py")?)?;
    if &rows != names {
        return Err(format!(
            "Python reply mappings differ from Rust exports: {rows:?}"
        ));
    }
    Ok(())
}

fn root(
    manifest: Option<&str>,
    cwd: impl FnOnce() -> Result<PathBuf, String>,
) -> Result<PathBuf, String> {
    manifest.map_or_else(cwd, |path| Ok(PathBuf::from(path)))
}

fn present(path: &Path, dir: bool) -> Result<bool, String> {
    match fs::symlink_metadata(path) {
        Ok(meta) if (dir && meta.is_dir()) || (!dir && meta.is_file()) => Ok(true),
        Ok(_) => Err(format!("unexpected file type: {}", path.display())),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(false),
        Err(error) => Err(format!("{}: {error}", path.display())),
    }
}

fn walk(dir: &Path, excluded: &Path, names: &mut BTreeSet<String>) -> Result<(), String> {
    let entries = fs::read_dir(dir).map_err(|error| format!("{}: {error}", dir.display()))?;
    for entry in entries {
        let entry = entry.map_err(|error| error.to_string())?;
        let path = entry.path();
        let kind = entry.file_type().map_err(|error| error.to_string())?;
        if path == excluded || kind.is_symlink() {
            continue;
        }
        if kind.is_dir() {
            walk(&path, excluded, names)?;
        } else if kind.is_file() && path.extension().is_some_and(|ext| ext == "rs") {
            let source = fs::read_to_string(&path)
                .map_err(|error| format!("{}: {error}", path.display()))?;
            names.extend(exports(&source));
        }
    }
    Ok(())
}

fn baseline() -> String {
    NAMES
        .iter()
        .map(|name| {
            let suffix = name.trim_start_matches("ccc_reply_");
            format!("(\"{name}\", baseline.has_{suffix}),\n")
        })
        .collect()
}

#[test]
fn actual_source_and_checkout_mapping() -> Result<(), String> {
    let root = root(option_env!("CARGO_MANIFEST_DIR"), || {
        std::env::current_dir().map_err(|error| format!("current_dir failed: {error}"))
    })?;
    let src = root.join("src");
    let src_exists = present(&src, true)?;
    let mut names = BTreeSet::new();
    if src_exists {
        walk(&src, &src.join("usage/reply_exports.rs"), &mut names)?;
    }
    let code = present(&root.join("wave/usage"), true)?;
    let tests = present(&root.join("tests"), true)?;
    let package = present(&root.join("Cargo.toml.orig"), false)?;
    let prior = if code && tests {
        let path = root.join("tests/installed/prior_metrics.py");
        Some(fs::read_to_string(&path).map_err(|error| format!("{}: {error}", path.display()))?)
    } else {
        None
    };
    check(src_exists, code, tests, package, &names, prior.as_deref())
}

#[test]
fn missing_new_export_coverage_and_empty_exports_fail() {
    let mut names = expected();
    names.insert("ccc_reply_new".into());
    assert!(check(true, true, true, false, &names, Some(&baseline())).is_err());
    assert!(check(true, false, false, true, &names, None).is_err());
    assert!(check(true, false, false, true, &BTreeSet::new(), None).is_err());
}

#[test]
fn missing_stale_duplicate_and_bad_suffix_rows_fail() {
    let valid = baseline();
    let missing = valid.lines().skip(1).collect::<Vec<_>>().join("\n");
    let stale = format!("{valid}(\"ccc_reply_stale\", baseline.has_stale),\n");
    let duplicate = format!("{valid}(\"ccc_reply_body\", baseline.has_body),\n");
    let bad_suffix = valid.replace("baseline.has_body", "baseline.has_thread");
    for rows in [missing, stale, duplicate, bad_suffix, String::new()] {
        assert!(check(true, true, true, false, &expected(), Some(&rows)).is_err());
    }
}

#[test]
fn multiline_declarations_and_line_comments() {
    let source = concat!(
        "// pub extern \"C\" fn ccc_reply_ignored() {}\n",
        "pub\nunsafe\nextern\n\"C\"\nfn\nccc_reply_body() {}\n",
        "pub // comment between tokens\nextern \"C\" fn ccc_reply_thread() {}\n"
    );
    let names = BTreeSet::from(["ccc_reply_body".into(), "ccc_reply_thread".into()]);
    assert_eq!(exports(source), names);
}

#[test]
fn package_skip_and_missing_baseline_use_explicit_flags() {
    let valid = baseline();
    for (code, tests, marker, prior, succeeds) in [
        (false, false, true, None, true),
        (false, false, false, None, false),
        (true, false, true, None, false),
        (false, true, true, None, false),
        (true, false, false, None, false),
        (false, true, false, None, false),
        (true, true, false, None, false),
        (true, true, false, Some(valid.as_str()), true),
        (true, true, true, Some(valid.as_str()), true),
    ] {
        assert_eq!(
            check(true, code, tests, marker, &expected(), prior).is_ok(),
            succeeds
        );
        assert!(check(false, code, tests, marker, &expected(), prior).is_err());
    }
}

#[test]
fn root_choices_and_cwd_failure() {
    assert_eq!(
        root(Some("manifest"), || panic!("cwd must not be used")).unwrap(),
        PathBuf::from("manifest")
    );
    assert_eq!(
        root(None, || Ok(PathBuf::from("cwd"))).unwrap(),
        PathBuf::from("cwd")
    );
    assert!(root(None, || Err("current_dir failed".into())).is_err());
}
