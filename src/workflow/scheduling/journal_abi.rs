//! Unix byte-buffer ABI for the durable queue journal.

use std::ffi::OsStr;
use std::os::unix::ffi::OsStrExt;
use std::path::Path;

use super::{Graph, Journal, JournalError};

#[path = "retained.rs"]
mod retained;

/// Applies one journal operation using binding `bi>i`; `n` is the total byte length.
///
/// The buffer contains five little-endian i64 fields, an event byte, and the raw bytes
/// of an absolute, trusted private directory. Event 0 creates `queue`; 255 inspects it
/// after release. Events 1..=49 append through the legacy exclusive handle.
/// After path and graph validation, 249 probes support and returns 659 without I/O.
/// Event 250 creates and retains an exclusive journal, returning its state. Events
/// 129..=177 append event minus 128 through that handle. Event 251 releases it and
/// returns 0. Retained requests must match the creating thread, process, raw directory
/// bytes and graph. Nested retained creation is rejected. Failures return -1.
///
/// # Safety
/// For a non-null pointer with length 42..=4137 and a nonwrapping address range,
/// `data` must reference `n` initialized bytes in one live allocation. Those bytes
/// must remain readable and unchanged for the duration of the call. The caller must
/// own the directory and keep it private, using a unique directory per revision.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_queue_journal(data: *const u8, n: i64) -> i64 {
    let result = std::panic::catch_unwind(|| {
        if data.is_null() || !(42..=4137).contains(&n) {
            return -1;
        }
        let len = n as usize;
        if data.addr().checked_add(len).is_none() {
            return -1;
        }
        // SAFETY: Length and address checks precede construction; the caller supplies
        // the remaining allocation, readability and immutability guarantees.
        let bytes = unsafe { std::slice::from_raw_parts(data, len) };
        match apply(bytes) {
            Ok(state) => state,
            Err(error) => failure(error),
        }
    });
    match result {
        Ok(state) => state,
        Err(payload) => {
            // A panic payload's destructor could panic across the C boundary.
            std::mem::forget(payload);
            -1
        }
    }
}

fn apply(bytes: &[u8]) -> Result<i64, JournalError> {
    let mut fields = [0; 5];
    for (field, chunk) in fields.iter_mut().zip(bytes[..40].chunks_exact(8)) {
        let mut encoded = [0; 8];
        encoded.copy_from_slice(chunk);
        *field = i64::from_le_bytes(encoded);
    }
    let path_bytes = &bytes[41..];
    let dir = Path::new(OsStr::from_bytes(path_bytes));
    if path_bytes.contains(&0) || !dir.is_absolute() {
        return Err(JournalError::Io(std::io::Error::new(
            std::io::ErrorKind::InvalidInput,
            "journal directory must be absolute and contain no NUL",
        )));
    }
    let [n, lo, hi, accepted, limit] = fields;
    let graph = Graph::new(n, lo, hi, accepted, limit)?;
    let event = bytes[40];
    match event {
        249 => return Ok(659),
        129..=177 | 250 | 251 => return retained::apply(dir, path_bytes, graph, event),
        _ => {}
    }
    let mut journal = if event == 0 {
        Journal::create(dir, "queue", graph)?
    } else {
        Journal::open(dir, "queue", graph)?
    };
    match event {
        0 | 255 => Ok(journal.state()),
        event => journal.append(event),
    }
}

fn failure(error: JournalError) -> i64 {
    match error {
        JournalError::Io(error) => {
            drop(error);
            -1
        }
        JournalError::InvalidGraph
        | JournalError::InvalidRunId
        | JournalError::InvalidEvent
        | JournalError::Busy
        | JournalError::Corrupt
        | JournalError::Mismatch
        | JournalError::Poisoned => -1,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs::{self, DirBuilder};
    use std::os::unix::fs::DirBuilderExt;
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicU64, Ordering};
    use std::time::{SystemTime, UNIX_EPOCH};
    const FIELDS: [i64; 5] = [1, 0, 0, 0, 2];
    const MISMATCH: [i64; 5] = [1, 0, 0, 1, 2];
    static NEXT: AtomicU64 = AtomicU64::new(0);
    struct TempDir(PathBuf);
    impl TempDir {
        fn new() -> Self {
            let nonce = SystemTime::now().duration_since(UNIX_EPOCH).unwrap();
            let path = std::env::temp_dir().join(format!(
                "ccc-queue-journal-abi-{}-{}-{}",
                std::process::id(),
                nonce.as_nanos(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            DirBuilder::new().mode(0o700).create(&path).unwrap();
            Self(path)
        }
    }
    impl Drop for TempDir {
        fn drop(&mut self) {
            fs::remove_dir_all(&self.0).expect("remove private test directory");
        }
    }
    fn invoke(dir: &Path, fields: [i64; 5], event: u8) -> i64 {
        let mut bytes = Vec::new();
        for field in fields {
            bytes.extend_from_slice(&field.to_le_bytes());
        }
        bytes.push(event);
        bytes.extend_from_slice(dir.as_os_str().as_bytes());
        // SAFETY: The vector remains live and unchanged throughout the call.
        unsafe { ccc_queue_journal(bytes.as_ptr(), bytes.len() as i64) }
    }
    fn expected(events: &[u8]) -> i64 {
        let [n, lo, hi, accepted, limit] = FIELDS;
        Graph::new(n, lo, hi, accepted, limit)
            .unwrap()
            .replay(events)
            .unwrap()
    }
    #[test]
    fn submit_and_reopen_inspect() {
        let dir = TempDir::new();
        assert_eq!(invoke(&dir.0, FIELDS, 0), expected(&[]));
        assert_eq!(invoke(&dir.0, FIELDS, 1), expected(&[1]));
        assert_eq!(invoke(&dir.0, FIELDS, 255), expected(&[1]));
        assert_eq!(invoke(&dir.0, FIELDS, 255), expected(&[1]));
    }
    #[test]
    fn duplicate_create_and_submit_are_denied() {
        let dir = TempDir::new();
        assert_eq!(invoke(&dir.0, FIELDS, 0), expected(&[]));
        assert_eq!(invoke(&dir.0, FIELDS, 1), expected(&[1]));
        assert_eq!(invoke(&dir.0, FIELDS, 0), -1);
        assert_eq!(invoke(&dir.0, FIELDS, 1), -1);
        assert_eq!(invoke(&dir.0, FIELDS, 255), expected(&[1]));
    }
    #[test]
    fn completion_survives_reopen() {
        let dir = TempDir::new();
        assert_eq!(invoke(&dir.0, FIELDS, 0), expected(&[]));
        assert_eq!(invoke(&dir.0, FIELDS, 1), expected(&[1]));
        assert_eq!(invoke(&dir.0, FIELDS, 17), expected(&[1, 17]));
        assert_eq!(invoke(&dir.0, FIELDS, 255), expected(&[1, 17]));
        assert_eq!(invoke(&dir.0, FIELDS, 17), -1);
    }
    #[test]
    fn graph_mismatch_preserves_existing_history() {
        let dir = TempDir::new();
        assert_eq!(invoke(&dir.0, FIELDS, 0), expected(&[]));
        assert_eq!(invoke(&dir.0, FIELDS, 1), expected(&[1]));
        for event in [0, 255, 17] {
            assert_eq!(invoke(&dir.0, MISMATCH, event), -1);
        }
        assert_eq!(invoke(&dir.0, FIELDS, 255), expected(&[1]));
    }
    #[test]
    fn existing_journal_is_required_and_lock_is_respected() {
        let dir = TempDir::new();
        assert_eq!(invoke(&dir.0, FIELDS, 1), -1);
        assert_eq!(invoke(&dir.0, FIELDS, 255), -1);
        assert!(!dir.0.join("queue.journal").exists());
        assert_eq!(invoke(&dir.0, FIELDS, 0), expected(&[]));
        let [n, lo, hi, accepted, limit] = FIELDS;
        let graph = Graph::new(n, lo, hi, accepted, limit).unwrap();
        let held = Journal::open(&dir.0, "queue", graph).unwrap();
        assert_eq!(invoke(&dir.0, FIELDS, 255), -1);
        assert_eq!(invoke(&dir.0, FIELDS, 1), -1);
        drop(held);
        assert_eq!(invoke(&dir.0, FIELDS, 255), expected(&[]));
    }
    #[test]
    fn invalid_buffers_and_paths_are_rejected() {
        let bytes = [0u8; 42];
        for len in [-1, 0, 41, 4138, i64::MAX] {
            // SAFETY: These lengths are rejected before accessing the pointer.
            assert_eq!(unsafe { ccc_queue_journal(bytes.as_ptr(), len) }, -1);
        }
        // SAFETY: Null and wrapping address ranges are rejected before dereferencing.
        unsafe {
            assert_eq!(ccc_queue_journal(std::ptr::null(), 42), -1);
            let wrapping = std::ptr::without_provenance::<u8>(usize::MAX - 16);
            assert_eq!(ccc_queue_journal(wrapping, 42), -1);
        }
        assert_eq!(invoke(Path::new("relative"), FIELDS, 0), -1);
        let nul = Path::new(OsStr::from_bytes(b"/invalid\0directory"));
        assert_eq!(invoke(nul, FIELDS, 0), -1);
        let empty = Path::new(OsStr::from_bytes(b""));
        assert_eq!(invoke(empty, FIELDS, 0), -1);
    }
    include!("retained_test.rs");
}
