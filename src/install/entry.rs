//! Pick a fixed adapter route for exact CLI targets; all else stays on ccc_preview.py.
use std::path::{Path, PathBuf};

const ADAPTER: &str = "scripts/wave/entry_adapter.py";
const TOOLS: [&str; 6] = [
    "tools",
    "install-tools",
    "verify-tools",
    "select",
    "scope",
    "clear-scope",
];

/// Return the adapter route name followed by its remaining args, or None for passthrough.
pub fn select(argv: &[String], cwd: Option<&str>) -> Option<Vec<String>> {
    let words: Vec<&str> = argv.iter().map(String::as_str).collect();
    let (name, skip) = match words.as_slice() {
        ["csetup", "storage", ..] => ("storage", 2),
        ["cclose"] => ("cclose", 1),
        ["csetup", "sessions"] => ("sessions", 2),
        ["csetup"] => return cwd.map(|dir| owned(&["tools", "tools", dir])),
        ["csetup", tool, ..] if TOOLS.contains(tool) => ("tools", 1),
        ["wave", ..] => ("wave", 1),
        _ => return None,
    };
    let mut route = vec![name.to_owned()];
    route.extend_from_slice(&argv[skip..]);
    Some(route)
}

/// Use the adapter only when installed and the route is exact; otherwise keep the old path.
pub fn plan(root: &Path, argv: &[String], cwd: Option<&str>) -> Option<(PathBuf, Vec<String>)> {
    let adapter = root.join(ADAPTER);
    if !adapter.is_file() {
        return None;
    }
    select(argv, cwd).map(|route| (adapter, route))
}

fn owned(words: &[&str]) -> Vec<String> {
    words.iter().map(|word| (*word).to_owned()).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn v(words: &[&str]) -> Vec<String> {
        owned(words)
    }

    #[test]
    fn routes_exact_targets() {
        let cwd = Some("/work");
        let cases: [(&[&str], &[&str]); 8] = [
            (&["wave", "run", "x"], &["wave", "run", "x"]),
            (&["csetup", "storage", "set"], &["storage", "set"]),
            (&["cclose"], &["cclose"]),
            (&["csetup", "sessions"], &["sessions"]),
            (&["csetup"], &["tools", "tools", "/work"]),
            (&["csetup", "tools", "/p"], &["tools", "tools", "/p"]),
            (&["csetup", "clear-scope"], &["tools", "clear-scope"]),
            (
                &["csetup", "select", "a", "b"],
                &["tools", "select", "a", "b"],
            ),
        ];
        for (argv, want) in cases {
            assert_eq!(select(&v(argv), cwd), Some(v(want)), "{argv:?}");
        }
        for tool in TOOLS {
            assert_eq!(
                select(&v(&["csetup", tool]), cwd),
                Some(v(&["tools", tool]))
            );
        }
    }

    #[test]
    fn passes_through_unknown_aliases_and_extras() {
        let cases: [&[&str]; 10] = [
            &[],
            &["cclose", "x"],
            &["csetup", "sessions", "x"],
            &["csetup", "other"],
            &["ccc"],
            &["cgo", "wave"],
            &["crdy"],
            &["Wave"],
            &["x", "wave"],
            &["storage"],
        ];
        for argv in cases {
            assert_eq!(select(&v(argv), Some("/work")), None, "{argv:?}");
        }
    }

    #[test]
    fn keeps_empty_values() {
        assert_eq!(select(&v(&["wave"]), None), Some(v(&["wave"])));
        assert_eq!(select(&v(&["wave", ""]), None), Some(v(&["wave", ""])));
        assert_eq!(
            select(&v(&["csetup", "storage", ""]), None),
            Some(v(&["storage", ""]))
        );
        assert_eq!(
            select(&v(&["csetup", "scope", ""]), None),
            Some(v(&["tools", "scope", ""]))
        );
        assert_eq!(select(&v(&["csetup", ""]), Some("/w")), None);
        assert_eq!(select(&v(&[""]), Some("/w")), None);
    }

    #[test]
    fn falls_back_without_adapter_or_cwd() {
        assert_eq!(select(&v(&["csetup"]), None), None);
        let root = std::env::temp_dir().join(format!("ccc-entry-test-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(root.join("scripts/wave")).unwrap();
        let argv = v(&["wave", "go"]);
        assert_eq!(plan(&root, &argv, None), None);
        fs::write(root.join(ADAPTER), "").unwrap();
        assert_eq!(
            plan(&root, &argv, None),
            Some((root.join(ADAPTER), v(&["wave", "go"])))
        );
        assert_eq!(plan(&root, &v(&["ccc"]), None), None);
        fs::remove_dir_all(&root).unwrap();
    }
}
