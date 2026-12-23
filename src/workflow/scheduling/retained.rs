//! Thread-local ownership of one exclusive durable journal.

use std::cell::RefCell;
use std::mem::ManuallyDrop;
use std::path::Path;

use super::{Graph, Journal, JournalError};

struct Held {
    path: Vec<u8>,
    graph: Graph,
    pid: u32,
    journal: ManuallyDrop<Journal>,
}

impl Drop for Held {
    fn drop(&mut self) {
        if self.pid == std::process::id() {
            // SAFETY: The journal is initialized at construction and dropped exactly
            // once here. ManuallyDrop prevents an additional automatic drop.
            unsafe { ManuallyDrop::drop(&mut self.journal) };
        }
        // A forked child must not run Journal::drop: its explicit unlock would
        // release the parent's shared lock. Leave the inherited descriptor open
        // for the operating system to close at process exit without that unlock.
    }
}

thread_local! {
    static HELD: RefCell<Option<Held>> = const { RefCell::new(None) };
}

pub(super) fn apply(dir: &Path, path: &[u8], graph: Graph, event: u8) -> Result<i64, JournalError> {
    HELD.try_with(|slot| {
        let mut slot = slot.try_borrow_mut().map_err(|_| JournalError::Busy)?;
        if event == 250 {
            if slot.is_some() {
                return Err(JournalError::Busy);
            }
            let journal = Journal::create(dir, "queue", graph)?;
            let state = journal.state();
            *slot = Some(Held {
                path: path.to_vec(),
                graph,
                pid: std::process::id(),
                journal: ManuallyDrop::new(journal),
            });
            return Ok(state);
        }
        let held = slot.as_mut().ok_or(JournalError::Mismatch)?;
        if held.path.as_slice() != path || held.graph.0 != graph.0 || held.pid != std::process::id()
        {
            return Err(JournalError::Mismatch);
        }
        match event {
            251 => {
                drop(slot.take());
                Ok(0)
            }
            129..=177 => held.journal.append(event - 128),
            _ => Err(JournalError::InvalidEvent),
        }
    })
    .map_err(|_| JournalError::Busy)?
}
