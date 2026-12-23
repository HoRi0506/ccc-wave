use super::engine_ok;
use std::fs::{self, DirBuilder};
use std::os::unix::fs::DirBuilderExt;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

const CALLABLES: [&str; 4] = [
    "ccc_queue_drive",
    "ccc_queue_journal",
    "ccc_child_lease",
    "ccc_retry_plan",
];

static NEXT: AtomicU64 = AtomicU64::new(0);

/// Private temporary root whose name contains spaces; removed on drop.
struct TempRoot(PathBuf);

impl TempRoot {
    fn new() -> Self {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("system clock before epoch")
            .as_nanos();
        let serial = NEXT.fetch_add(1, Ordering::Relaxed);
        let pid = std::process::id();
        let path = std::env::temp_dir().join(format!("engine checks {pid} {nanos} {serial}"));
        // Non-recursive create fails if the path exists, so it is never shared.
        DirBuilder::new()
            .mode(0o700)
            .create(&path)
            .expect("create private temp root");
        Self(path)
    }

    fn with_module(source: &str) -> Self {
        let root = Self::new();
        let wave = root.create_wave();
        fs::write(wave.join("native_metrics.py"), source).expect("write native_metrics.py");
        root
    }

    fn create_wave(&self) -> PathBuf {
        let wave = self.0.join("scripts").join("wave");
        fs::create_dir_all(&wave).expect("create scripts/wave");
        wave
    }

    fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for TempRoot {
    fn drop(&mut self) {
        if let Err(error) = fs::remove_dir_all(&self.0) {
            let message = format!("cleanup of {} failed: {error}", self.0.display());
            if std::thread::panicking() {
                eprintln!("{message}");
            } else {
                panic!("{message}");
            }
        }
    }
}

fn probe(source: &str) -> bool {
    let root = TempRoot::with_module(source);
    engine_ok(root.path())
}

fn open_returning(expression: &str) -> String {
    format!("def _open():\n    return {expression}\n")
}

/// Module exposing every callable, except that `target` is replaced or omitted.
fn module_with(target: &str, replacement: Option<&str>) -> String {
    let mut entries = Vec::new();
    for name in CALLABLES {
        if name != target {
            entries.push(format!("'{name}': len"));
        } else if let Some(value) = replacement {
            entries.push(format!("'{name}': {value}"));
        }
    }
    open_returning(&format!("{{{}}}", entries.join(", ")))
}

#[test]
fn accepts_all_callables_in_root_with_spaces() {
    let source = module_with(CALLABLES[0], Some("len"));
    let root = TempRoot::with_module(&source);
    assert!(root.path().to_string_lossy().contains(' '));
    assert!(engine_ok(root.path()));
}

#[test]
fn rejects_missing_root_directory_or_module() {
    let root = TempRoot::new();
    assert!(!engine_ok(&root.path().join("does not exist")));
    assert!(!engine_ok(root.path()), "scripts/wave is missing");
    root.create_wave();
    assert!(!engine_ok(root.path()), "native_metrics.py is missing");
}

#[test]
fn rejects_broken_module() {
    let cases = [
        ("syntax error", "def _open(:\n"),
        ("import failure", "raise RuntimeError('broken import')\n"),
        ("missing _open", ""),
        ("noncallable _open", "_open = None\n"),
        (
            "_open failure",
            "def _open():\n    raise OSError('broken open')\n",
        ),
    ];
    for (label, source) in cases {
        assert!(!probe(source), "{label} must fail");
    }
}

#[test]
fn rejects_abi_mismatch() {
    assert!(!probe(&open_returning("None")));
}

#[test]
fn rejects_non_dict_result() {
    let names = CALLABLES.map(|name| format!("'{name}'")).join(", ");
    assert!(!probe(&open_returning(&format!("[{names}]"))));
    assert!(!probe(&open_returning("{}")), "empty dict must fail");
}

#[test]
fn rejects_non_dict_object_with_get() {
    let source = concat!(
        "class Funcs:\n",
        "    def get(self, name, default=None):\n",
        "        return len\n",
        "\n",
        "def _open():\n",
        "    return Funcs()\n",
    );
    assert!(!probe(source), "non-dict with get() must fail");
}

#[test]
fn rejects_each_absent_callable() {
    for name in CALLABLES {
        let source = module_with(name, None);
        assert!(!probe(&source), "absent {name} must fail");
    }
}

#[test]
fn rejects_each_noncallable_entry() {
    for name in CALLABLES {
        for value in ["None", "1"] {
            let source = module_with(name, Some(value));
            assert!(!probe(&source), "{name} = {value} must fail");
        }
    }
}
