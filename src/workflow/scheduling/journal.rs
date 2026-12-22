//! Durable, run-scoped journal of queue events; it never performs or repeats external work.
//!
//! Layout: a fixed header (magic, graph, zero-padded run id, checksum) followed by fixed-size
//! records (event byte, chained checksum). Any deviation fails closed, including a header left
//! incomplete by a crash during `create`.
//!
//! Checksums detect accidental damage, not tampering, and a file cut exactly at a record
//! boundary is a valid shorter history. The caller must own the directory and keep it private.

use std::fs::{self, File, OpenOptions, TryLockError};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};

use super::replay;

const MAGIC: &[u8; 8] = b"CCCQJ\x00\x00\x01";
const GRAPH_END: usize = 8 + 5 * 8;
const MAX_RUN_ID: usize = 64;
const HEADER_BODY: usize = GRAPH_END + MAX_RUN_ID;
const HEADER_LEN: usize = HEADER_BODY + 8;
const RECORD_LEN: usize = 1 + 8;
/// Eight lanes submitted and settled once each, plus one cancel and one interrupt.
const MAX_EVENTS: usize = 8 * 2 + 2;
const MAX_LEN: usize = HEADER_LEN + MAX_EVENTS * RECORD_LEN;
/// One byte past the maximum, so an oversized file always reads as a torn record.
const READ_LIMIT: u64 = MAX_LEN as u64 + 1;
const CHECKSUM_SEED: u64 = 0xcbf2_9ce4_8422_2325;

#[derive(Debug)]
#[cfg_attr(not(test), allow(dead_code))]
pub(crate) enum JournalError {
    InvalidGraph,
    InvalidRunId,
    /// The event is not legal in the current state; nothing was written.
    InvalidEvent,
    /// Another handle holds the exclusive lock.
    Busy,
    /// The stored history is torn, damaged or not a legal event sequence.
    Corrupt,
    /// The stored history belongs to another run or graph.
    Mismatch,
    /// An earlier append failed part-way; reopen to learn what is on disk.
    Poisoned,
    Io(io::Error),
}

impl From<io::Error> for JournalError {
    fn from(error: io::Error) -> Self {
        Self::Io(error)
    }
}

/// Validated, immutable queue parameters: n, lo, hi, accepted, limit.
#[derive(Clone, Copy, Debug)]
#[cfg_attr(not(test), allow(dead_code))]
pub(crate) struct Graph([i64; 5]);

impl Graph {
    #[cfg_attr(not(test), allow(dead_code))]
    pub(crate) fn new(
        n: i64,
        lo: i64,
        hi: i64,
        accepted: i64,
        limit: i64,
    ) -> Result<Self, JournalError> {
        let graph = Self([n, lo, hi, accepted, limit]);
        graph.replay(&[]).ok_or(JournalError::InvalidGraph)?;
        Ok(graph)
    }

    fn replay(self, events: &[u8]) -> Option<i64> {
        let [n, lo, hi, accepted, limit] = self.0;
        replay(n, lo, hi, accepted, limit, events)
    }
}

/// Exclusive handle to one run's history; the lock lasts as long as the handle.
#[derive(Debug)]
#[cfg_attr(not(test), allow(dead_code))]
pub(crate) struct Journal {
    file: File,
    graph: Graph,
    events: Vec<u8>,
    chain: u64,
    state: i64,
    poisoned: bool,
}

impl Journal {
    /// Starts a new history. Fails if one already exists for this run id.
    #[cfg_attr(not(test), allow(dead_code))]
    pub(crate) fn create(dir: &Path, run_id: &str, graph: Graph) -> Result<Self, JournalError> {
        let path = journal_path(dir, run_id)?;
        let header = encode_header(run_id, graph);
        let mut file = OpenOptions::new()
            .read(true)
            .append(true)
            .create_new(true)
            .open(path)?;
        lock(&file)?;
        file.write_all(&header)?;
        Self::recover(dir, file, graph, &header, &header)
    }

    /// Reopens an existing history and recovers its state without running anything.
    #[cfg_attr(not(test), allow(dead_code))]
    pub(crate) fn open(dir: &Path, run_id: &str, graph: Graph) -> Result<Self, JournalError> {
        let path = journal_path(dir, run_id)?;
        if !fs::symlink_metadata(&path)?.file_type().is_file() {
            return Err(JournalError::Corrupt);
        }
        let file = OpenOptions::new().read(true).append(true).open(path)?;
        lock(&file)?;
        let mut bytes = Vec::new();
        Read::take(&file, READ_LIMIT).read_to_end(&mut bytes)?;
        Self::recover(dir, file, graph, &encode_header(run_id, graph), &bytes)
    }

    /// Validates `bytes`, then syncs: a previous owner may have died between write and sync.
    fn recover(
        dir: &Path,
        file: File,
        graph: Graph,
        header: &[u8],
        bytes: &[u8],
    ) -> Result<Self, JournalError> {
        let (events, chain) = decode(bytes, header)?;
        let state = graph.replay(&events).ok_or(JournalError::Corrupt)?;
        file.sync_all()?;
        File::open(dir)?.sync_all()?;
        Ok(Self {
            file,
            graph,
            events,
            chain,
            state,
            poisoned: false,
        })
    }

    /// Last acknowledged replay state, in the encoding of `replay`.
    #[cfg_attr(not(test), allow(dead_code))]
    pub(crate) fn state(&self) -> i64 {
        self.state
    }

    /// Validates and durably records one event, returning the new state only after the sync.
    /// A rejected event writes nothing; an I/O failure disables further appends.
    #[cfg_attr(not(test), allow(dead_code))]
    pub(crate) fn append(&mut self, event: u8) -> Result<i64, JournalError> {
        if self.poisoned {
            return Err(JournalError::Poisoned);
        }
        // Speculative: undone if illegal; after an I/O failure the poisoned handle never reads it.
        self.events.push(event);
        let Some(state) = self.graph.replay(&self.events) else {
            self.events.pop();
            return Err(JournalError::InvalidEvent);
        };
        let (record, chain) = seal(self.chain, event);
        self.poisoned = true;
        self.file.write_all(&record)?;
        self.file.sync_all()?;
        self.poisoned = false;
        self.chain = chain;
        self.state = state;
        Ok(state)
    }
}

impl Drop for Journal {
    fn drop(&mut self) {
        // Covers a forked child sharing the descriptor; on failure, closing still unlocks.
        let _ = self.file.unlock();
    }
}

fn journal_path(dir: &Path, run_id: &str) -> Result<PathBuf, JournalError> {
    let allowed = |b: u8| b.is_ascii_alphanumeric() || b == b'-' || b == b'_';
    if run_id.is_empty() || run_id.len() > MAX_RUN_ID || !run_id.bytes().all(allowed) {
        return Err(JournalError::InvalidRunId);
    }
    Ok(dir.join(format!("{run_id}.journal")))
}

fn lock(file: &File) -> Result<(), JournalError> {
    file.try_lock().map_err(|error| match error {
        TryLockError::WouldBlock => JournalError::Busy,
        TryLockError::Error(error) => JournalError::Io(error),
    })
}

/// FNV-1a, continued from `seed`.
fn checksum(seed: u64, bytes: &[u8]) -> u64 {
    bytes.iter().fold(seed, |hash, byte| {
        (hash ^ u64::from(*byte)).wrapping_mul(0x0000_0100_0000_01b3)
    })
}

/// `run_id` must already have passed `journal_path`.
fn encode_header(run_id: &str, graph: Graph) -> [u8; HEADER_LEN] {
    let mut header = [0; HEADER_LEN];
    header[..8].copy_from_slice(MAGIC);
    for (slot, field) in header[8..GRAPH_END].chunks_mut(8).zip(graph.0) {
        slot.copy_from_slice(&field.to_le_bytes());
    }
    header[GRAPH_END..GRAPH_END + run_id.len()].copy_from_slice(run_id.as_bytes());
    let sum = checksum(CHECKSUM_SEED, &header[..HEADER_BODY]);
    header[HEADER_BODY..].copy_from_slice(&sum.to_le_bytes());
    header
}

fn seal(chain: u64, event: u8) -> ([u8; RECORD_LEN], u64) {
    let next = checksum(chain, &[event]);
    let mut record = [event; RECORD_LEN];
    record[1..].copy_from_slice(&next.to_le_bytes());
    (record, next)
}

/// Returns the stored events and the checksum the next record continues from.
fn decode(bytes: &[u8], expected: &[u8]) -> Result<(Vec<u8>, u64), JournalError> {
    let split = bytes.split_at_checked(HEADER_LEN);
    let (header, body) = split.ok_or(JournalError::Corrupt)?;
    let mut chain = checksum(CHECKSUM_SEED, &header[..HEADER_BODY]);
    if header[HEADER_BODY..] != chain.to_le_bytes() {
        return Err(JournalError::Corrupt);
    }
    if header != expected {
        return Err(JournalError::Mismatch);
    }
    let mut events = Vec::new();
    // A torn final chunk is shorter than a sealed record, so it never compares equal.
    for record in body.chunks(RECORD_LEN) {
        let (sealed, next) = seal(chain, record[0]);
        if record != sealed {
            return Err(JournalError::Corrupt);
        }
        events.push(record[0]);
        chain = next;
    }
    Ok((events, chain))
}

#[cfg(test)]
#[path = "journal_tests.rs"]
mod journal_tests;
