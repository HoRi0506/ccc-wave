use super::{Graph, Journal, JournalError};
use std::ffi::OsString;
use std::fs::{self, DirBuilder};
use std::os::unix::fs::DirBuilderExt;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

const RUN: &str = "run";
const SEQUENCES: [&[u8]; 2] = [&[1, 2, 3, 18, 17, 19], &[1, 2, 34, 48, 17]];

static NEXT_DIR: AtomicU64 = AtomicU64::new(0);

/// Private directory owned by one test and removed when it ends.
struct TempDir(PathBuf);

impl TempDir {
    fn new() -> Self {
        let id = NEXT_DIR.fetch_add(1, Ordering::Relaxed);
        let name = format!("journal-incremental-{}-{id}", std::process::id());
        let path = std::env::temp_dir().join(name);
        // Non-recursive creation fails if the path exists, so cleanup only removes our own dir.
        DirBuilder::new()
            .mode(0o700)
            .create(&path)
            .expect("create private temp dir");
        Self(path)
    }

    fn path(&self) -> &Path {
        &self.0
    }

    /// Every file name and its content, independent of the journal's naming scheme.
    fn snapshot(&self) -> Vec<(OsString, Vec<u8>)> {
        let mut files: Vec<_> = fs::read_dir(&self.0)
            .expect("read temp dir")
            .map(|entry| {
                let entry = entry.expect("read temp dir entry");
                let bytes = fs::read(entry.path()).expect("read journal file");
                (entry.file_name(), bytes)
            })
            .collect();
        files.sort();
        files
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        if let Err(error) = fs::remove_dir_all(&self.0) {
            eprintln!("failed to remove {}: {error}", self.0.display());
        }
    }
}

fn graph() -> Graph {
    Graph::new(3, 0, 0, 0, 3).unwrap()
}

fn replay(events: &[u8]) -> i64 {
    graph().replay(events).expect("valid event sequence")
}

#[test]
fn every_prefix_matches_replay_live_and_after_reopen() {
    for events in SEQUENCES {
        for len in 0..=events.len() {
            let prefix = &events[..len];
            let dir = TempDir::new();
            let mut journal = Journal::create(dir.path(), RUN, graph()).expect("create journal");
            assert_eq!(journal.state(), replay(&[]), "fresh journal");
            for (index, &event) in prefix.iter().enumerate() {
                let expected = replay(&prefix[..=index]);
                let returned = journal.append(event).expect("append valid event");
                assert_eq!(returned, expected, "returned {:?}", &prefix[..=index]);
                assert_eq!(journal.state(), expected, "live {:?}", &prefix[..=index]);
            }
            drop(journal);

            let reopened = Journal::open(dir.path(), RUN, graph()).expect("reopen journal");
            assert_eq!(reopened.state(), replay(prefix), "reopened {prefix:?}");
        }
    }
}

#[test]
fn appends_continue_from_reopened_state() {
    for events in SEQUENCES {
        let dir = TempDir::new();
        drop(Journal::create(dir.path(), RUN, graph()).expect("create journal"));
        for (index, &event) in events.iter().enumerate() {
            let mut journal = Journal::open(dir.path(), RUN, graph()).expect("reopen journal");
            assert_eq!(journal.state(), replay(&events[..index]));
            let returned = journal.append(event).expect("append after reopen");
            assert_eq!(returned, replay(&events[..=index]));
            assert_eq!(journal.state(), returned);
        }
        let journal = Journal::open(dir.path(), RUN, graph()).expect("final reopen");
        assert_eq!(journal.state(), replay(events));
    }
}

#[test]
fn duplicate_submit_leaves_state_and_file_unchanged() {
    let dir = TempDir::new();
    let mut journal = Journal::create(dir.path(), RUN, graph()).expect("create journal");
    let empty_files = dir.snapshot();
    journal.append(1).expect("first submit");
    let files = dir.snapshot();
    assert_ne!(files, empty_files, "accepted event must reach the file");
    let state = journal.state();
    assert_eq!(state, replay(&[1]));

    let duplicate = journal.append(1);
    assert!(matches!(duplicate, Err(JournalError::InvalidEvent)));
    assert_eq!(journal.state(), state);
    assert_eq!(dir.snapshot(), files);

    let expected = replay(&[1, 2]);
    assert_eq!(journal.append(2).expect("valid event"), expected);
    assert_eq!(journal.state(), expected);
    drop(journal);

    let reopened = Journal::open(dir.path(), RUN, graph()).expect("reopen journal");
    assert_eq!(reopened.state(), expected);
}
