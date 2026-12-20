use super::*;

const STRUCTS: &str = "CacheDetail state uncached fresh
CostPair actual baseline
ForkCounts input cached output
ReportPairs codex_input codex_cached claude_input claude_cached
BatchCounts input output cached written";

fn fixture() -> (PathBuf, String) {
    let root = fresh_directory(&std::env::temp_dir()).unwrap();
    fs::create_dir_all(root.join("src/owned")).unwrap();
    fs::write(root.join("src/lib.rs"), "mod owned;\n").unwrap();
    let mut text = String::from("#![allow(dead_code)]\n");
    for line in STRUCTS.lines() {
        let (name, fields) = line.split_once(' ').unwrap();
        let fields = fields
            .split_whitespace()
            .map(|field| format!("{field}: i64"))
            .collect::<Vec<_>>()
            .join(", ");
        text.push_str(&format!("#[repr(C)] pub struct {name} {{ {fields} }}\n"));
    }
    for (name, wire) in crate::signatures::expected() {
        let signature = signature(&name, wire).unwrap();
        let (arguments, result) = signature[1..].split_once(") -> ").unwrap();
        let arguments = arguments
            .split(", ")
            .filter(|argument| !argument.is_empty())
            .enumerate()
            .map(|(index, argument)| format!("_a{index}: {argument}"))
            .collect::<Vec<_>>()
            .join(", ");
        text.push_str(&format!(
            "pub extern \"C\" fn {name}({arguments}) -> {result} {{ panic!() }}\n"
        ));
    }
    fs::write(root.join("src/owned/mod.rs"), &text).unwrap();
    (root, text)
}

#[test]
fn valid_declarations_preserve_source_and_accept_safe_coercion() {
    let (root, text) = fixture();
    check(&root, &root).unwrap();
    assert_eq!(
        fs::read_to_string(root.join("src/owned/mod.rs")).unwrap(),
        text
    );
    let unsafe_text = text.replacen("pub extern", "pub unsafe extern", 1);
    fs::write(root.join("src/owned/mod.rs"), &unsafe_text).unwrap();
    check(&root, &root).unwrap();
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn invalid_inventory_codes_and_rust_types_are_rejected() {
    assert!(signature("ccc_version", "x>i").is_err());
    assert!(signature("ccc_version", ">x").is_err());
    assert!(signature("ccc_version", "i").is_err());
    assert_eq!(
        signature("ccc_storage_groups", "iip>i").unwrap(),
        "(i64, i64, *mut i64) -> i64"
    );
    let (root, text) = fixture();
    let version = "pub extern \"C\" fn ccc_version() -> i64 { panic!() }\n";
    let unknown = "pub extern \"C\" fn ccc_unknown() -> i64 { 0 }\n";
    for (changed, message) in [
        (text.replace(version, ""), "missing source declarations"),
        (format!("{text}{version}"), "duplicate source declaration"),
        (
            format!("{text}{unknown}"),
            "unregistered source declaration",
        ),
        (
            text.replace("fn ccc_version() -> i64", "fn ccc_version() -> i32"),
            "rustc failed",
        ),
        (text.replace("_a0: i64", "_a0: i32"), "rustc failed"),
        (format!("{text}\ninvalid Rust\n"), "rustc failed"),
        (
            format!("{text}pub extern \"C\" fn ccc_bad\n"),
            "missing '('",
        ),
    ] {
        fs::write(root.join("src/owned/mod.rs"), changed).unwrap();
        let error = check(&root, &root).unwrap_err();
        assert!(error.contains(message), "{error}");
    }
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn return_layout_probes_reject_mismatched_structs() {
    assert!(return_layout::probe("Unknown", "value").is_err());
    assert!(return_layout::probe("CostPair", "actual").is_err());
    assert!(return_layout::probe("CostPair", "actual,").is_err());
    assert_eq!(return_layout::probe_for("() -> i64", ""), Ok(None));
    assert!(return_layout::probe_for("() -> CostPair", "").is_err());
    assert!(return_layout::probe_for("()", ">i").is_err());
    let listed = "input,output,cached,written";
    let report = return_layout::probe("ReportPairs", listed).unwrap();
    assert!(report.contains("offset_of!(ReportPairs, claude_cached) == 24"));
    assert!(report.contains("== 24, \"CCC_LAYOUT:ReportPairs:offset:claude_cached\");\n"));
    assert!(report.contains("== 32, \"CCC_LAYOUT:ReportPairs:size\");\n"));
    assert!(report.contains("\"CCC_LAYOUT:ReportPairs:align\");\n"));
    let (root, text) = fixture();
    for (changed, code, marker) in [
        (
            text.replace("actual: i64, baseline: i64", "baseline: i64, actual: i64"),
            "E0080",
            Some("CCC_LAYOUT:CostPair:offset:actual"),
        ),
        (
            text.replace("fresh: i64 }", "fresh: i64, extra: i64 }"),
            "E0080",
            Some("CCC_LAYOUT:CacheDetail:size"),
        ),
        (
            text.replace("baseline: i64", "baseline: u64"),
            "E0308",
            None,
        ),
        (
            text.replacen("#[repr(C)]", "#[repr(C, packed)]", 1),
            "E0080",
            Some("CCC_LAYOUT:CacheDetail:align"),
        ),
        (
            text.replace("claude_cached: i64", "written: i64"),
            "E0609",
            None,
        ),
    ] {
        fs::write(root.join("src/owned/mod.rs"), changed).unwrap();
        let error = check(&root, &root).unwrap_err();
        assert!(error.contains("rustc failed"), "{error}");
        assert!(has_error(&error, code), "{code}: {error}");
        if let Some(marker) = marker {
            assert!(has_layout_error(&error, marker), "{marker}: {error}");
        }
    }
    fs::write(root.join("src/owned/mod.rs"), &text).unwrap();
    check(&root, &root).unwrap();
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn diagnostic_markers_require_exact_code_and_word() {
    let marker = "CCC_LAYOUT:CostPair:offset:actual";
    let line = |text: &str| format!("<anon>:1:15: error[E0080]: evaluation panicked: {text}: x\n");
    assert!(has_layout_error(&line(marker), marker));
    assert!(has_layout_error(
        &format!("error[E0080]: {marker}\n"),
        marker
    ));
    assert!(has_error(&line(marker), "E0080"));
    assert!(has_error(
        "src/a.rs:3:9: error[E0308]: mismatched\n",
        "E0308"
    ));
    assert!(has_error("error[E0609]: no field\n", "E0609"));
    for rejected in [
        line("NOT_CCC_LAYOUT:CostPair:offset:actual"),
        line("CCC_LAYOUT:CostPair:offset:actual_extra"),
        line("CCC_LAYOUT:CostPair:offset:actual:extra"),
        line("CCC_LAYOUT:CostPair:offset:baseline"),
        line("CCC_LAYOUT:CostPair:offset:actual:"),
        line("CCC_LAYOUT:CostPair:offset"),
        format!("<anon>:1:15: error[E0080]: evaluation panicked\n{marker}\n"),
        format!("<anon>:1:15: warning: error[E0080]: {marker}\n"),
        format!("a.rs:1:2: warning: b.rs:3:4: error[E0080]: {marker}\n"),
        format!("warning: b.rs:3:4: error[E0080]: {marker}\n"),
        format!("warning: error[E0080]: {marker}\n"),
        format!("<anon>:1:15: error[E0308]: {marker}\n"),
        format!("<anon>:1:15: error[E0080] {marker}\n"),
        format!("<anon>:1:15: error[E0080]:{marker}\n"),
        format!("<anon>:x:15: error[E0080]: {marker}\n"),
        format!(":1:15: error[E0080]: {marker}\n"),
    ] {
        assert!(!has_layout_error(&rejected, marker), "{rejected}");
    }
    for rejected in [
        "warning: error[E0308]: x",
        "a.rs:1:2: warning: error[E0308]: x",
        "a.rs:1:2: warning: b.rs:3:4: error[E0308]: x",
        "note: b.rs:3:4: error[E0308]: x",
        "note: see error[E0308]: x",
        "error[E03080]: x",
        "error[E0308]x",
        "a.rs:1:2: error[E0080]: x",
    ] {
        assert!(!has_error(rejected, "E0308"), "{rejected}");
    }
}

#[cfg(unix)]
#[test]
fn links_and_invalid_source_entries_are_rejected() {
    let (root, _) = fixture();
    assert!(
        check(&root, &root.join("src"))
            .unwrap_err()
            .contains("outside")
    );
    assert!(check(&root.join("missing"), &root).is_err());
    fs::rename(root.join("src"), root.join("original")).unwrap();
    std::os::unix::fs::symlink(root.join("original"), root.join("src")).unwrap();
    assert!(
        check(&root, &root)
            .unwrap_err()
            .contains("ordinary directory")
    );
    fs::remove_file(root.join("src")).unwrap();
    fs::rename(root.join("original"), root.join("src")).unwrap();
    std::os::unix::fs::symlink(root.join("src/owned/mod.rs"), root.join("src/alias.rs")).unwrap();
    assert!(check(&root, &root).unwrap_err().contains("symbolic link"));
    fs::remove_file(root.join("src/alias.rs")).unwrap();
    let listener = std::os::unix::net::UnixListener::bind(root.join("src/socket")).unwrap();
    assert!(check(&root, &root).unwrap_err().contains("nonregular"));
    drop(listener);
    fs::remove_dir_all(root).unwrap();
}
