mod profiles;
mod signatures;
mod source_abi;

use std::collections::BTreeSet;
use std::ffi::OsStr;
use std::io::{self, Read};
use std::path::Path;
use std::process::{Command, ExitCode};

fn insert_name(names: &mut BTreeSet<String>, name: &str) -> Result<(), String> {
    let valid = name.strip_prefix("ccc_").is_some_and(|suffix| {
        !suffix.is_empty()
            && suffix
                .bytes()
                .all(|byte| byte.is_ascii_alphanumeric() || byte == b'_')
    });
    if !valid {
        return Err(format!("malformed ccc_* symbol: {name:?}"));
    }
    if !names.insert(name.to_owned()) {
        return Err(format!("duplicate ccc_* symbol: {name}"));
    }
    Ok(())
}

fn parse_symbols(output: &str, darwin: bool) -> Result<BTreeSet<String>, String> {
    let mut names = BTreeSet::new();
    for line in output.lines() {
        if let Some(raw) = line.split_whitespace().last() {
            let name = if darwin {
                raw.strip_prefix('_').unwrap_or(raw)
            } else {
                raw
            };
            if name.starts_with("ccc_") {
                insert_name(&mut names, name)?;
            }
        }
    }
    if names.is_empty() {
        return Err("nm exported no ccc_* symbols".to_owned());
    }
    Ok(names)
}

fn parse_bindings(input: &str) -> Result<BTreeSet<String>, String> {
    let mut names = BTreeSet::new();
    for name in input.lines() {
        insert_name(&mut names, name)?;
    }
    if names.is_empty() {
        return Err("no callable ccc_* bindings supplied".to_owned());
    }
    Ok(names)
}

fn compare(exports: &BTreeSet<String>, bindings: &BTreeSet<String>) -> Result<(), String> {
    let missing = exports.difference(bindings).cloned().collect::<Vec<_>>();
    let extra = bindings.difference(exports).cloned().collect::<Vec<_>>();
    if !missing.is_empty() || !extra.is_empty() {
        return Err(format!(
            "binding mismatch: missing bindings [{}]; extra bindings [{}]",
            missing.join(", "),
            extra.join(", ")
        ));
    }
    Ok(())
}

fn exported_symbols(library: &OsStr) -> Result<BTreeSet<String>, String> {
    let (flags, darwin): (&[&str], bool) = match std::env::consts::OS {
        "macos" => (&["-gU"], true),
        "linux" => (&["-D", "--defined-only"], false),
        other => return Err(format!("unsupported platform: {other}")),
    };
    let output = Command::new("/usr/bin/nm")
        .args(flags)
        .arg(library)
        .env("LC_ALL", "C")
        .output()
        .map_err(|error| format!("could not run nm: {error}"))?;
    let stdout = std::str::from_utf8(&output.stdout)
        .map_err(|error| format!("nm stdout is not UTF-8: {error}"))?;
    let stderr = std::str::from_utf8(&output.stderr)
        .map_err(|error| format!("nm stderr is not UTF-8: {error}"))?;
    if !output.status.success() {
        return Err(format!("nm failed ({}): {}", output.status, stderr.trim()));
    }
    parse_symbols(stdout, darwin)
}

fn run() -> Result<(), String> {
    run_with(std::env::args_os().skip(1))
}

fn run_with(mut args: impl Iterator<Item = std::ffi::OsString>) -> Result<(), String> {
    let usage =
        "usage: binding-audit LIBRARY [PRIOR_COMMIT] | binding-audit --check-source PROJECT TEMP";
    let library = args.next().ok_or(usage)?;
    if library == "--check-source" {
        let project = args.next().ok_or(usage)?;
        let temporary = args.next().ok_or(usage)?;
        if args.next().is_some() {
            return Err(usage.to_owned());
        }
        return source_abi::check(Path::new(&project), Path::new(&temporary));
    }
    let commit = args
        .next()
        .map(|value| value.into_string().map_err(|_| "prior commit is not UTF-8"))
        .transpose()?;
    if args.next().is_some() {
        return Err(usage.to_owned());
    }
    let mut input = String::new();
    io::stdin()
        .read_to_string(&mut input)
        .map_err(|error| format!("could not read UTF-8 bindings: {error}"))?;
    let names = match commit.as_deref() {
        Some(commit) => signatures::validate_prior(&input, commit)?,
        None => signatures::validate(&input)?,
    };
    let bindings = parse_bindings(&names)?;
    let exports = exported_symbols(&library)?;
    compare(&exports, &bindings)
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("binding audit: {error}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn names(values: &[&str]) -> BTreeSet<String> {
        values.iter().map(|value| (*value).to_owned()).collect()
    }

    #[test]
    fn source_mode_requires_exact_arguments() {
        for values in [
            vec!["--check-source"],
            vec!["--check-source", "project"],
            vec!["--check-source", "project", "temp", "extra"],
        ] {
            let args = values.into_iter().map(std::ffi::OsString::from);
            assert!(run_with(args).unwrap_err().starts_with("usage:"));
        }
    }

    #[test]
    fn synthetic_darwin_symbols() {
        let output = "library.dylib:\n00000010 T _ccc_z\n00000020 T _ccc_a\n\
                      00000030 T _unrelated\n00000040 T __ccc_hidden\n";
        assert_eq!(
            parse_symbols(output, true).unwrap(),
            names(&["ccc_a", "ccc_z"])
        );
    }

    #[test]
    fn synthetic_linux_symbols() {
        let output = "00000010 T ccc_z\n00000020 T ccc_a\n\
                      00000030 T unrelated\n00000040 T _ccc_hidden\n";
        assert_eq!(
            parse_symbols(output, false).unwrap(),
            names(&["ccc_a", "ccc_z"])
        );
    }

    #[test]
    fn exact_sets_match_independent_of_order() {
        let exports = parse_symbols("10 T ccc_z\n20 T ccc_a\n", false).unwrap();
        let bindings = parse_bindings("ccc_a\nccc_z\n").unwrap();
        assert_eq!(compare(&exports, &bindings), Ok(()));
    }

    #[test]
    fn missing_and_extra_bindings_are_reported() {
        let exports = names(&["ccc_a", "ccc_missing"]);
        let bindings = names(&["ccc_a", "ccc_extra"]);
        assert_eq!(
            compare(&exports, &bindings).unwrap_err(),
            "binding mismatch: missing bindings [ccc_missing]; extra bindings [ccc_extra]"
        );
        assert!(
            compare(&exports, &names(&["ccc_a"]))
                .unwrap_err()
                .contains("missing bindings [ccc_missing]; extra bindings []")
        );
        assert!(
            compare(&names(&["ccc_a"]), &bindings)
                .unwrap_err()
                .contains("missing bindings []; extra bindings [ccc_extra]")
        );
    }

    #[test]
    fn duplicate_symbols_and_bindings_are_rejected() {
        for (output, darwin) in [
            ("10 T _ccc_a\n20 T _ccc_a\n", true),
            ("10 T ccc_a\n20 T ccc_a\n", false),
        ] {
            let error = parse_symbols(output, darwin).unwrap_err();
            assert!(error.contains("duplicate"));
        }
        let error = parse_bindings("ccc_a\nccc_a\n").unwrap_err();
        assert!(error.contains("duplicate"));
    }

    #[test]
    fn empty_inventories_are_rejected() {
        for darwin in [false, true] {
            for output in ["", "\n", "10 T unrelated\n"] {
                assert!(parse_symbols(output, darwin).is_err());
            }
        }
        for input in ["", "\n"] {
            assert!(parse_bindings(input).is_err());
        }
    }

    #[test]
    fn malformed_names_are_rejected() {
        for name in ["ccc_", "ccc_bad-name", "ccc_é"] {
            assert!(parse_bindings(name).is_err());
            assert!(parse_symbols(&format!("10 T {name}\n"), false).is_err());
            assert!(parse_symbols(&format!("10 T _{name}\n"), true).is_err());
        }
        for input in [" ccc_a", "ccc_a ", "unrelated", "ccc_a\n\nccc_b\n"] {
            assert!(parse_bindings(input).is_err());
        }
    }
}
