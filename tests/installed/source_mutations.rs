use std::collections::BTreeMap;
use std::fs::{self, DirBuilder, OpenOptions};
use std::io::{self, Write};
use std::os::unix::fs::{DirBuilderExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};

type Tree = BTreeMap<PathBuf, Option<String>>;

static SCRATCH: AtomicUsize = AtomicUsize::new(0);
const REPLY_BODY: &str = "fn ccc_reply_body(total: i64, reasoning: i64, messages: i64) -> i64";

struct Scratch(Option<PathBuf>);

impl Scratch {
    fn new(label: &str) -> Scratch {
        let parent = std::env::temp_dir();
        let parent = parent.canonicalize().expect("temporary root");
        let path = parent.join(format!(
            "source-mutations-{label}-{}-{}-{}",
            std::process::id(),
            SCRATCH.fetch_add(1, Ordering::Relaxed),
            nanos()
        ));
        let mut builder = DirBuilder::new();
        builder.mode(0o700).create(&path).expect("scratch");
        let metadata = fs::metadata(&path).expect("scratch metadata");
        let mode = metadata.permissions().mode() & 0o777;
        assert_eq!(mode, 0o700, "scratch directory must be private");
        Scratch(Some(path))
    }

    fn path(&self) -> &Path {
        self.0.as_deref().expect("scratch already removed")
    }

    fn remove(mut self) {
        let path = self.0.take().expect("scratch already removed");
        fs::remove_dir_all(&path).expect("remove scratch");
        assert!(!path.exists(), "scratch directory remains");
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let Some(path) = self.0.take() else {
            return;
        };
        if let Err(error) = fs::remove_dir_all(&path) {
            eprintln!("cannot remove {}: {error}", path.display());
        }
    }
}

fn nanos() -> u128 {
    let now = std::time::SystemTime::now();
    let elapsed = now.duration_since(std::time::UNIX_EPOCH);
    elapsed.expect("clock after epoch").as_nanos()
}

fn project_root() -> PathBuf {
    let file = Path::new(file!());
    let file = file.canonicalize().expect("canonical test path");
    let installed = file.parent().expect("test directory");
    assert!(installed.ends_with("tests/installed"));
    let project = installed.parent().and_then(Path::parent);
    project.expect("project root").to_path_buf()
}

fn snapshot(root: &Path) -> io::Result<Tree> {
    if !fs::symlink_metadata(root)?.file_type().is_dir() {
        return Err(io::Error::other("source root must be a directory"));
    }
    let mut tree = Tree::new();
    walk(root, Path::new(""), &mut tree)?;
    Ok(tree)
}

fn walk(root: &Path, relative: &Path, tree: &mut Tree) -> io::Result<()> {
    for entry in fs::read_dir(root.join(relative))? {
        let entry = entry?;
        let path = entry.path();
        let name = relative.join(entry.file_name());
        let kind = fs::symlink_metadata(&path)?.file_type();
        if kind.is_symlink() {
            let message = format!("symbolic link rejected: {}", path.display());
            return Err(io::Error::other(message));
        } else if kind.is_dir() {
            tree.insert(name.clone(), None);
            walk(root, &name, tree)?;
        } else if !kind.is_file() {
            let message = format!("special file rejected: {}", path.display());
            return Err(io::Error::other(message));
        } else if name.extension().is_some_and(|value| value == "rs") {
            tree.insert(name, Some(fs::read_to_string(&path)?));
        }
    }
    Ok(())
}

fn materialize(tree: &Tree, root: &Path) -> io::Result<()> {
    fs::create_dir(root)?;
    for (name, content) in tree {
        let path = root.join(name);
        match content {
            None => fs::create_dir(&path)?,
            Some(text) => {
                let mut options = OpenOptions::new();
                let mut file = options.write(true).create_new(true).open(&path)?;
                file.write_all(text.as_bytes())?;
            }
        }
    }
    Ok(())
}

fn is_field_pair(first: &str, second: &str) -> bool {
    first.trim() == "pub actual: i64," && second == "    pub baseline: i64,\n"
}

fn swap_cost_pair_fields(text: &str) -> String {
    let mut lines: Vec<&str> = text.split_inclusive('\n').collect();
    let found: Vec<usize> = (1..lines.len())
        .filter(|&index| is_field_pair(lines[index - 1], lines[index]))
        .collect();
    assert_eq!(found.len(), 1, "expected one actual/baseline field pair");
    lines.swap(found[0] - 1, found[0]);
    lines.concat()
}

fn rename_reply_body(text: &str, name: &str) -> String {
    assert_eq!(text.matches(REPLY_BODY).count(), 1, "signature");
    let renamed = REPLY_BODY.replacen("ccc_reply_body", name, 1);
    let result = text.replacen(REPLY_BODY, &renamed, 1);
    assert_eq!(result.matches(&renamed).count(), 1, "renamed");
    assert_eq!(result.matches(REPLY_BODY).count(), 0, "original");
    result
}

struct Mutation {
    label: &'static str,
    file: &'static str,
    edit: fn(&str) -> String,
    layout: Option<&'static str>,
    needles: &'static [&'static str],
}

fn mutations() -> [Mutation; 4] {
    [
        Mutation {
            label: "swapped CostPair fields",
            file: "usage/cost_pair.rs",
            edit: swap_cost_pair_fields,
            layout: Some("CCC_LAYOUT:CostPair:offset:actual"),
            needles: &["rustc failed"],
        },
        Mutation {
            label: "ordinary reply body name",
            file: "usage/reply_body.rs",
            edit: |text| rename_reply_body(text, "reply_body_mutated"),
            layout: None,
            needles: &["missing source declarations: ccc_reply_body"],
        },
        Mutation {
            label: "unregistered reply body name",
            file: "usage/reply_body.rs",
            edit: |text| rename_reply_body(text, "ccc_fake"),
            layout: None,
            needles: &["unregistered source declaration: ccc_fake"],
        },
        Mutation {
            label: "duplicate reply body name",
            file: "usage/reply_body.rs",
            edit: |text| rename_reply_body(text, "ccc_version"),
            layout: None,
            needles: &["duplicate source declaration: ccc_version"],
        },
    ]
}

#[test]
fn mutated_source_copies_fail_for_specific_reasons() {
    let project = project_root();
    let source = project.join("src");
    let original = snapshot(&source).expect("read source tree");
    let expected = crate::signatures::expected();
    for name in ["ccc_cost_pair", "ccc_reply_body", "ccc_version"] {
        assert!(expected.contains_key(name), "unregistered {name}");
    }
    assert!(!expected.contains_key("ccc_fake"));
    let scratch = Scratch::new("audit");
    assert!(!scratch.path().starts_with(&project));
    let copy = scratch.path().join("project");
    fs::create_dir(&copy).expect("copy project");
    let copied = copy.join("src");
    materialize(&original, &copied).expect("copy source tree");
    assert_eq!(snapshot(&copied).expect("read copy"), original);
    let mut runs = 0;
    let mut run_check = || {
        runs += 1;
        let work = scratch.path().join(format!("work-{runs}"));
        fs::create_dir(&work).expect("work directory");
        super::check(&copy, &work)
    };
    run_check().expect("unmodified source copy must pass");
    for mutation in mutations() {
        let target = copied.join(mutation.file);
        let before = original.get(Path::new(mutation.file));
        let before = before.and_then(Option::as_deref).expect(mutation.file);
        let after = (mutation.edit)(before);
        assert_ne!(after, before, "{}", mutation.label);
        fs::write(&target, &after).expect("write mutation");
        let error = run_check().expect_err(mutation.label);
        for needle in mutation.needles {
            assert!(error.contains(needle), "{}: {error}", mutation.label);
        }
        let compiled = error.contains("rustc failed");
        assert_eq!(compiled, mutation.layout.is_some(), "{error}");
        if let Some(marker) = mutation.layout {
            assert!(super::has_layout_error(&error, marker), "{error}");
        }
        fs::write(&target, before).expect("restore mutation");
        assert_eq!(snapshot(&copied).expect("read copy"), original);
    }
    assert_eq!(snapshot(&source).expect("reread source"), original);
    scratch.remove();
}

#[test]
fn snapshot_rejects_symbolic_links() {
    let scratch = Scratch::new("links");
    let root = scratch.path().join("src");
    fs::create_dir(&root).expect("source directory");
    fs::write(root.join("lib.rs"), "").expect("source file");
    let alias = root.join("alias.rs");
    let linked = std::os::unix::fs::symlink("lib.rs", &alias);
    linked.expect("file link");
    let error = snapshot(&root).expect_err("link accepted");
    assert!(error.to_string().contains("symbolic link rejected"));
    let alias_root = scratch.path().join("linked");
    let linked = std::os::unix::fs::symlink(&root, &alias_root);
    linked.expect("root link");
    assert!(snapshot(&alias_root).is_err());
    scratch.remove();
}
