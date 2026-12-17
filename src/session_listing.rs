//! Validates packed session aliases and classifies current membership.

const ALIAS_BYTES: usize = 16;
const LIST_LIMIT: i64 = 32;
const INVALID: i64 = -1;
const UNKNOWN: i64 = 0;
const CONNECTED: i64 = 1;
const DISCONNECTED: i64 = 2;

/// Classifies the current alias against connected and disconnected aliases.
///
/// The buffer holds `1 + connected + disconnected` aliases of 16 lowercase
/// ASCII hex bytes each: current first, then connected, then disconnected.
/// Returns -1 for invalid input, duplicates or overlap, otherwise 0 unknown,
/// 1 connected or 2 disconnected.
///
/// # Safety
/// If both counts are in `0..=32`, `ptr` is non-null and `byte_len` equals the
/// exact packed size, `ptr` must reference `byte_len` initialized bytes in one
/// live allocation that stay readable and unmodified during this call.
pub unsafe fn classify(ptr: *const u8, byte_len: i64, connected: i64, disconnected: i64) -> i64 {
    let Some((len, connected)) = layout(connected, disconnected) else {
        return INVALID;
    };
    if ptr.is_null() || usize::try_from(byte_len) != Ok(len) {
        return INVALID;
    }
    // SAFETY: `ptr` is non-null, `len` was checked against `byte_len`, and the
    // caller guarantees that many readable, unmodified bytes.
    let bytes = unsafe { std::slice::from_raw_parts(ptr, len) };
    classify_bytes(bytes, connected)
}

/// Returns the exact packed byte length and connected count, if in range.
fn layout(connected: i64, disconnected: i64) -> Option<(usize, usize)> {
    let range = 0..=LIST_LIMIT;
    if !range.contains(&connected) || !range.contains(&disconnected) {
        return None;
    }
    let connected = usize::try_from(connected).ok()?;
    let disconnected = usize::try_from(disconnected).ok()?;
    Some(((1 + connected + disconnected) * ALIAS_BYTES, connected))
}

fn is_alias_byte(byte: u8) -> bool {
    byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte)
}

fn classify_bytes(bytes: &[u8], connected: usize) -> i64 {
    if !bytes.iter().all(|&byte| is_alias_byte(byte)) {
        return INVALID;
    }
    let chunks = bytes.chunks_exact(ALIAS_BYTES);
    if !chunks.remainder().is_empty() {
        return INVALID;
    }
    let aliases: Vec<&[u8]> = chunks.collect();
    let Some((current, listed)) = aliases.split_first() else {
        return INVALID;
    };
    if connected > listed.len() || has_duplicate(listed) {
        return INVALID;
    }
    let (sessions, disconnected) = listed.split_at(connected);
    if sessions.contains(current) {
        CONNECTED
    } else if disconnected.contains(current) {
        DISCONNECTED
    } else {
        UNKNOWN
    }
}

/// Detects duplicates within and between both lists (at most 64 aliases).
fn has_duplicate(aliases: &[&[u8]]) -> bool {
    aliases
        .iter()
        .enumerate()
        .any(|(index, alias)| aliases[index + 1..].contains(alias))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn alias(index: usize) -> Vec<u8> {
        format!("{index:016x}").into_bytes()
    }

    fn pack(current: usize, connected: &[usize], disconnected: &[usize]) -> Vec<u8> {
        let mut bytes = alias(current);
        for &index in connected.iter().chain(disconnected) {
            bytes.extend(alias(index));
        }
        bytes
    }

    fn run_len(bytes: &[u8], byte_len: i64, connected: i64, disconnected: i64) -> i64 {
        // SAFETY: `bytes` is a live slice; any `byte_len` other than its exact
        // length is rejected before a slice is formed.
        unsafe { classify(bytes.as_ptr(), byte_len, connected, disconnected) }
    }

    fn run(bytes: &[u8], connected: i64, disconnected: i64) -> i64 {
        let len = i64::try_from(bytes.len()).unwrap();
        run_len(bytes, len, connected, disconnected)
    }

    #[test]
    fn classifies_membership() {
        assert_eq!(run(&pack(1, &[1, 2], &[3]), 2, 1), CONNECTED);
        assert_eq!(run(&pack(3, &[1, 2], &[3]), 2, 1), DISCONNECTED);
        assert_eq!(run(&pack(9, &[1, 2], &[3]), 2, 1), UNKNOWN);
        assert_eq!(run(&pack(9, &[], &[]), 0, 0), UNKNOWN);
        assert_eq!(run(&pack(9, &[], &[9]), 0, 1), DISCONNECTED);
    }

    #[test]
    fn accepts_boundary_lists() {
        let connected: Vec<usize> = (1..=32).collect();
        let disconnected: Vec<usize> = (33..=64).collect();
        assert_eq!(
            run(&pack(64, &connected, &disconnected), 32, 32),
            DISCONNECTED
        );
        assert_eq!(run(&pack(1, &connected, &disconnected), 32, 32), CONNECTED);
        assert_eq!(run(&pack(0, &connected, &disconnected), 32, 32), UNKNOWN);
    }

    #[test]
    fn rejects_out_of_range_counts() {
        let connected: Vec<usize> = (1..=33).collect();
        assert_eq!(run(&pack(0, &connected, &[]), 33, 0), INVALID);
        assert_eq!(run(&pack(0, &[], &connected), 0, 33), INVALID);
        assert_eq!(run(&pack(0, &[], &[]), -1, 1), INVALID);
        assert_eq!(run(&pack(0, &[1], &[]), 1, -1), INVALID);
        assert_eq!(run(&pack(0, &[], &[]), i64::MAX, 0), INVALID);
    }

    #[test]
    fn rejects_null_and_wrong_length() {
        // SAFETY: A null pointer is rejected before any read.
        assert_eq!(unsafe { classify(std::ptr::null(), 16, 0, 0) }, INVALID);
        let bytes = pack(1, &[1], &[2]);
        for byte_len in [0, 15, 47, 49, 64, -48, i64::MIN, i64::MAX] {
            assert_eq!(run_len(&bytes, byte_len, 1, 1), INVALID);
        }
        assert_eq!(run_len(&bytes, 48, 1, 1), CONNECTED);
        assert_eq!(run(&bytes, 2, 1), INVALID);
        assert_eq!(run(&bytes, 1, 0), INVALID);
        assert_eq!(run(&bytes, 0, 1), INVALID);
    }

    #[test]
    fn rejects_invalid_ascii() {
        let base = pack(1, &[1], &[]);
        for (offset, byte) in [(3, b'A'), (20, b'F'), (5, b'g'), (0, b' '), (31, 0xff)] {
            let mut bytes = base.clone();
            bytes[offset] = byte;
            assert_eq!(run(&bytes, 1, 0), INVALID);
        }
        let upper = b"ABCDEFABCDEFABCD".to_vec();
        assert_eq!(run(&upper, 0, 0), INVALID);
    }

    #[test]
    fn rejects_duplicates_and_overlap() {
        assert_eq!(run(&pack(9, &[1, 1], &[]), 2, 0), INVALID);
        assert_eq!(run(&pack(9, &[], &[2, 2]), 0, 2), INVALID);
        assert_eq!(run(&pack(9, &[1, 2], &[3, 2]), 2, 2), INVALID);
        assert_eq!(run(&pack(2, &[2], &[2]), 1, 1), INVALID);
    }
}
