use super::*;
use std::sync::atomic::{AtomicU32, Ordering};

static NEXT_DIR: AtomicU32 = AtomicU32::new(0);

struct TestDir(PathBuf);

impl TestDir {
    fn new() -> Self {
        let serial = NEXT_DIR.fetch_add(1, Ordering::Relaxed);
        let name = format!("queue-journal-{}-{serial}", std::process::id());
        let path = std::env::temp_dir().join(name);
        fs::create_dir(&path).unwrap();
        Self(path)
    }

    fn file(&self) -> PathBuf {
        self.0.join("run.journal")
    }

    fn create(&self) -> Result<Journal, JournalError> {
        Journal::create(&self.0, "run", graph())
    }

    fn open(&self) -> Result<Journal, JournalError> {
        Journal::open(&self.0, "run", graph())
    }
}

impl Drop for TestDir {
    fn drop(&mut self) {
        if let Err(error) = fs::remove_dir_all(&self.0) {
            eprintln!("could not remove {}: {error}", self.0.display());
        }
    }
}

/// Two independent lanes, nothing accepted yet.
fn graph() -> Graph {
    Graph::new(2, 0, 0, 0, 2).unwrap()
}

fn packed(done: i64, busy: i64, next: i64, status: i64) -> i64 {
    done | (busy << 8) | (next << 16) | (status << 20)
}

fn reason<T: std::fmt::Debug>(result: Result<T, JournalError>) -> String {
    format!("{:?}", result.unwrap_err())
}

#[test]
fn reopen_after_interruption_resumes_recorded_state() {
    let dir = TestDir::new();
    let mut journal = dir.create().unwrap();
    assert_eq!(journal.state(), packed(0, 0, 1, 0));
    assert_eq!(journal.append(1).unwrap(), packed(0, 1, 2, 0));
    drop(journal);

    let mut journal = dir.open().unwrap();
    assert_eq!(journal.state(), packed(0, 1, 2, 0));
    assert_eq!(reason(journal.append(1)), "InvalidEvent");
    assert_eq!(journal.append(17).unwrap(), packed(1, 0, 2, 0));
    assert_eq!(journal.append(2).unwrap(), packed(1, 2, 0, 0));
    assert_eq!(journal.append(18).unwrap(), packed(3, 0, 0, 1));
    drop(journal);
    assert_eq!(dir.open().unwrap().state(), packed(3, 0, 0, 1));
}

#[test]
fn duplicate_after_reopen_changes_nothing_and_allows_completion() {
    let dir = TestDir::new();
    dir.create().unwrap().append(1).unwrap();
    let before = fs::read(dir.file()).unwrap();
    let mut journal = dir.open().unwrap();
    assert_eq!(reason(journal.append(1)), "InvalidEvent");
    assert_eq!(journal.state(), packed(0, 1, 2, 0));
    assert_eq!(fs::read(dir.file()).unwrap(), before);
    assert_eq!(journal.append(17).unwrap(), packed(1, 0, 2, 0));
}

#[test]
fn longest_history_reopens() {
    let dir = TestDir::new();
    let wide = Graph::new(8, 0, 0, 0, 2).unwrap();
    let mut journal = Journal::create(&dir.0, "run", wide).unwrap();
    for lane in 1..=8 {
        journal.append(lane).unwrap();
        journal.append(16 + lane).unwrap();
    }
    journal.append(48).unwrap();
    journal.append(49).unwrap();
    assert_eq!(reason(journal.append(49)), "InvalidEvent");
    drop(journal);
    assert_eq!(fs::read(dir.file()).unwrap().len(), MAX_LEN);
    let journal = Journal::open(&dir.0, "run", wide).unwrap();
    assert_eq!(journal.state(), packed(0xff, 0, 0, 4));
}

#[test]
fn invalid_event_writes_nothing_and_keeps_journal_usable() {
    let dir = TestDir::new();
    let mut journal = dir.create().unwrap();
    let before = fs::read(dir.file()).unwrap();
    for event in [0, 2, 9, 17, 33, 50, 255] {
        assert_eq!(reason(journal.append(event)), "InvalidEvent");
    }
    assert_eq!(fs::read(dir.file()).unwrap(), before);
    assert_eq!(journal.state(), packed(0, 0, 1, 0));
    journal.append(1).unwrap();
}

#[test]
fn second_owner_is_refused_until_release() {
    let dir = TestDir::new();
    let mut journal = dir.create().unwrap();
    assert_eq!(reason(dir.open()), "Busy");
    std::thread::scope(|scope| {
        let other = scope.spawn(|| reason(dir.open()));
        assert_eq!(other.join().unwrap(), "Busy");
    });
    journal.append(1).unwrap();
    drop(journal);
    assert_eq!(dir.open().unwrap().state(), packed(0, 1, 2, 0));
}

#[test]
fn create_never_replaces_and_open_never_creates() {
    let dir = TestDir::new();
    let Err(JournalError::Io(error)) = dir.open() else {
        panic!("missing journal was opened");
    };
    assert_eq!(error.kind(), io::ErrorKind::NotFound);
    assert!(!dir.file().exists());

    drop(dir.create().unwrap());
    let before = fs::read(dir.file()).unwrap();
    let Err(JournalError::Io(error)) = dir.create() else {
        panic!("existing journal was replaced");
    };
    assert_eq!(error.kind(), io::ErrorKind::AlreadyExists);
    assert_eq!(fs::read(dir.file()).unwrap(), before);
}

#[test]
fn torn_or_damaged_bytes_are_rejected() {
    let dir = TestDir::new();
    let mut journal = dir.create().unwrap();
    journal.append(1).unwrap();
    journal.append(17).unwrap();
    drop(journal);
    let good = fs::read(dir.file()).unwrap();

    for cut in 0..good.len() {
        if cut >= HEADER_LEN && (cut - HEADER_LEN).is_multiple_of(RECORD_LEN) {
            continue;
        }
        fs::write(dir.file(), &good[..cut]).unwrap();
        assert_eq!(reason(dir.open()), "Corrupt", "cut at {cut}");
    }
    for index in 0..good.len() {
        let mut bad = good.clone();
        bad[index] ^= 1;
        fs::write(dir.file(), &bad).unwrap();
        assert_eq!(reason(dir.open()), "Corrupt", "byte {index}");
    }
    let mut long = good.clone();
    long.resize(MAX_LEN + RECORD_LEN, 0);
    fs::write(dir.file(), &long).unwrap();
    assert_eq!(reason(dir.open()), "Corrupt");

    fs::write(dir.file(), &good).unwrap();
    assert_eq!(dir.open().unwrap().state(), packed(1, 0, 2, 0));
}

#[test]
fn well_formed_but_illegal_history_is_rejected() {
    let dir = TestDir::new();
    let mut journal = dir.create().unwrap();
    journal.append(1).unwrap();
    let (record, _) = seal(journal.chain, 1);
    drop(journal);
    let mut bytes = fs::read(dir.file()).unwrap();
    bytes.extend_from_slice(&record);
    fs::write(dir.file(), &bytes).unwrap();
    assert_eq!(reason(dir.open()), "Corrupt");
}

#[test]
fn non_regular_file_is_rejected() {
    let dir = TestDir::new();
    fs::create_dir(dir.file()).unwrap();
    assert_eq!(reason(dir.open()), "Corrupt");
}

#[test]
fn other_run_or_graph_is_rejected() {
    let dir = TestDir::new();
    drop(dir.create().unwrap());
    fs::copy(dir.file(), dir.0.join("other.journal")).unwrap();
    let other_run = Journal::open(&dir.0, "other", graph());
    assert_eq!(reason(other_run), "Mismatch");
    for (n, accepted, limit) in [(3, 0, 2), (2, 1, 2), (2, 0, 3)] {
        let changed = Graph::new(n, 0, 0, accepted, limit).unwrap();
        let opened = Journal::open(&dir.0, "run", changed);
        assert_eq!(reason(opened), "Mismatch");
    }
}

#[test]
fn unsafe_run_ids_are_rejected() {
    let dir = TestDir::new();
    let long = "x".repeat(MAX_RUN_ID + 1);
    for id in ["", "..", "a/b", "/a", "a\\b", "a.b", "a\0", "é", &long] {
        let created = Journal::create(&dir.0, id, graph());
        assert_eq!(reason(created), "InvalidRunId");
        let opened = Journal::open(&dir.0, id, graph());
        assert_eq!(reason(opened), "InvalidRunId");
    }
    assert_eq!(fs::read_dir(&dir.0).unwrap().count(), 0);
    Journal::create(&dir.0, &long[1..], graph()).unwrap();
}

#[test]
fn invalid_graphs_are_rejected() {
    for (n, accepted, limit) in [
        (0, 0, 2),
        (9, 0, 2),
        (2, 4, 2),
        (2, -1, 2),
        (2, 0, 1),
        (2, 0, 4),
    ] {
        let built = Graph::new(n, 0, 0, accepted, limit);
        assert_eq!(reason(built), "InvalidGraph");
    }
}

#[test]
fn failed_write_is_not_acknowledged_and_disables_handle() {
    let dir = TestDir::new();
    let mut journal = dir.create().unwrap();
    // A read-only descriptor makes the next write fail.
    journal.file = File::open(dir.file()).unwrap();
    assert!(matches!(journal.append(1), Err(JournalError::Io(_))));
    assert_eq!(journal.state(), packed(0, 0, 1, 0));
    assert_eq!(reason(journal.append(1)), "Poisoned");
    drop(journal);
    assert_eq!(dir.open().unwrap().state(), packed(0, 0, 1, 0));
}
