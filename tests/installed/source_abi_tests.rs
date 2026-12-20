use super::*;

fn fixture() -> (PathBuf, String) {
    let root = fresh_directory(&std::env::temp_dir()).unwrap();
    fs::create_dir_all(root.join("src/owned")).unwrap();
    fs::write(root.join("src/lib.rs"), "mod owned;\n").unwrap();
    let mut text = String::from("#![allow(dead_code)]\n");
    for name in "CacheDetail CostPair ForkCounts ReportPairs BatchCounts".split_whitespace() {
        text.push_str(&format!("#[repr(C)] pub struct {name} {{ value: i64 }}\n"));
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
