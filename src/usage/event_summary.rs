#[path = "reply_tags.rs"]
mod reply_tags;

#[path = "reply_body.rs"]
mod reply_body;

#[path = "reply_thread.rs"]
mod reply_thread;

#[path = "turn_selection.rs"]
mod turn_selection;

#[path = "turn_positions.rs"]
mod turn_positions;

#[cfg(test)]
#[path = "reply_exports.rs"]
mod reply_exports;

#[cfg(test)]
#[path = "event_rules.rs"]
mod event_rules;

#[cfg(test)]
#[path = "header_rules.rs"]
mod header_rules;

#[cfg(test)]
#[path = "turn_rules.rs"]
mod turn_rules;

/// Borrows a nonempty buffer after checking its length, nullness and address range.
///
/// # Safety
/// If the guards pass, `ptr` must reference `n` readable bytes in one allocation,
/// without concurrent mutation, for the entire returned lifetime.
unsafe fn checked_bytes<'a>(ptr: *const u8, n: i64, max: usize) -> Option<&'a [u8]> {
    let len = usize::try_from(n).ok()?;
    if ptr.is_null()
        || len == 0
        || len > max
        || len > isize::MAX as usize
        || ptr.addr().checked_add(len).is_none()
    {
        return None;
    }
    // SAFETY: The caller guarantees allocation, readability and lifetime.
    Some(unsafe { std::slice::from_raw_parts(ptr, len) })
}

/// Returns the sole turn.completed tag's 1-based index, or zero for none/multiple.
/// Unknown tags or invalid buffer guards return -1 for legacy fallback.
///
/// # Safety
/// For non-null pointers, lengths in 1..=8192 and non-overflowing address ranges,
/// `tags` must reference `n` readable bytes in one allocation, without concurrent
/// mutation, for the duration of this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_turn_index(tags: *const u8, n: i64) -> i64 {
    // SAFETY: The caller guarantees the buffer when the helper's guards pass.
    let Some(tags) = (unsafe { checked_bytes(tags, n, 8192) }) else {
        return -1;
    };
    turn_selection::turn_index(tags)
}

/// Packs up to four 1-based turn positions, lowest 14-bit slot first.
/// Returns zero for none, 1 << 56 for five or more, or -1 for invalid input.
/// Unknown tags take priority over the five-or-more sentinel.
///
/// # Safety
/// For non-null pointers, lengths in 1..=8192 and non-overflowing address ranges,
/// `tags` must reference `n` readable bytes in one allocation, without concurrent
/// mutation, for the duration of this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_turn_positions(tags: *const u8, n: i64) -> i64 {
    // SAFETY: The caller guarantees the buffer when the helper's guards pass.
    let Some(tags) = (unsafe { checked_bytes(tags, n, 8192) }) else {
        return -1;
    };
    turn_positions::positions(tags)
}

/// Diagnoses an already rejected reply; no result accepts a response.
/// Returns 1 boundary, 2 failed, 3 interior, 4 no messages, 5 multiple messages,
/// 6 missing thread ID, 7 answer JSON, or -1 to defer to legacy classification.
///
/// # Safety
/// For non-null pointers, lengths in 1..=8192 and non-overflowing address ranges,
/// `tags` must reference `n` readable bytes in one allocation without concurrent
/// mutation during this call. If classification reaches exactly one message and
/// `size` is 32 or 36, a non-null `uuid` with a non-overflowing address range must
/// likewise reference `size` readable bytes. Other paths do not read `uuid`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_reply_diagnostic(
    tags: *const u8,
    n: i64,
    uuid: *const u8,
    size: i64,
) -> i64 {
    // SAFETY: The caller guarantees the buffer when the helper's guards pass.
    let Some(tags) = (unsafe { checked_bytes(tags, n, 8192) }) else {
        return -1;
    };
    if let Some(diagnostic) = reply_tags::diagnostic(tags) {
        return diagnostic;
    }
    // SAFETY: Exactly one valid message remains, so the caller's conditional UUID
    // guarantee covers the thread helper's identical size gate and guards.
    unsafe { reply_thread::ccc_reply_thread(uuid, size) }
}

#[cfg(test)]
mod tests {
    use super::{ccc_reply_diagnostic, ccc_turn_index};
    use std::ptr;

    fn turn(tags: &[u8]) -> i64 {
        // SAFETY: The slice provides a readable, immutable allocation.
        unsafe { ccc_turn_index(tags.as_ptr(), tags.len() as i64) }
    }

    fn diagnostic(tags: &[u8], uuid: &[u8]) -> i64 {
        // SAFETY: Both slices remain readable and immutable throughout the call.
        unsafe {
            ccc_reply_diagnostic(
                tags.as_ptr(),
                tags.len() as i64,
                uuid.as_ptr(),
                uuid.len() as i64,
            )
        }
    }

    #[test]
    fn turn_indices_and_unknowns() {
        for (tags, expected) in [
            (&[0][..], 0),
            (&[1][..], 1),
            (&[0, 1, 0][..], 2),
            (&[1, 1][..], 0),
            (&[1, 1, 2][..], -1),
        ] {
            assert_eq!(turn(tags), expected);
        }
        for tag in 2..=u8::MAX {
            assert_eq!(turn(&[0, tag]), -1);
        }
        let mut tags = [0; 8192];
        tags[8191] = 1;
        assert_eq!(turn(&tags), 8192);
        assert_eq!(diagnostic(&[0; 8192], b""), 1);
    }

    #[test]
    fn invalid_abi_buffers_fall_back_without_reading() {
        let byte = 0;
        let overflow = ptr::without_provenance::<u8>(usize::MAX);
        // SAFETY: Every call fails a guard before borrowing either pointer.
        unsafe {
            for n in [i64::MIN, -1, 0, 8193, i64::MAX] {
                assert_eq!(ccc_turn_index(&byte, n), -1);
                assert_eq!(ccc_reply_diagnostic(&byte, n, overflow, 36), -1);
            }
            for tags in [ptr::null(), overflow] {
                assert_eq!(ccc_turn_index(tags, 1), -1);
                assert_eq!(ccc_reply_diagnostic(tags, 1, overflow, 36), -1);
            }
        }
    }

    #[test]
    fn diagnostic_priority_and_unknowns() {
        for (tags, expected) in [
            (&[4][..], 1),
            (&[1, 2][..], 1),
            (&[0, 2, 4][..], 1),
            (&[1, 2, 0, 4][..], 2),
            (&[1, 2, 0, 7][..], 1),
            (&[1, 2, 6, 6, 0, 3][..], 3),
            (&[1, 2, 3][..], 4),
            (&[1, 2, 5, 3][..], 4),
            (&[1, 2, 6, 6, 3][..], 5),
            (&[1, 2, 5, 6, 5, 3][..], 6),
        ] {
            assert_eq!(diagnostic(tags, b""), expected);
        }
        for tag in 0..=7 {
            if !matches!(tag, 5 | 6) {
                assert_eq!(diagnostic(&[1, 2, tag, 3], b""), 3);
            }
        }
        for tag in 8..=u8::MAX {
            for tags in [[tag, 2, 4], [1, tag, 4], [1, 2, tag]] {
                assert_eq!(diagnostic(&tags, b""), -1);
            }
            assert_eq!(diagnostic(&[1, 2, 6, 6, tag, 3], b""), -1);
        }
    }

    #[test]
    fn uuid_formats_and_legacy_fallback() {
        let tags = [1, 2, 6, 3];
        for uuid in [
            &b"0123456789abcdefABCDEF0123456789"[..],
            &b"01234567-89ab-cdef-ABCD-EF0123456789"[..],
        ] {
            assert_eq!(diagnostic(&tags, uuid), 7);
            for index in 0..uuid.len() {
                let mut invalid = uuid.to_vec();
                invalid[index] = b'g';
                assert_eq!(diagnostic(&tags, &invalid), -1);
            }
        }
        for uuid in [
            &b"{01234567-89ab-cdef-abcd-ef0123456789}"[..],
            &b"urn:uuid:01234567-89ab-cdef-abcd-ef0123456789"[..],
            &b"0123456789abcdefABCDEF0123456789abcd"[..],
            &b"01234567-89ab-cdef-abcd-ef012345678"[..],
        ] {
            assert_eq!(diagnostic(&tags, uuid), -1);
        }
        let overflow = ptr::without_provenance::<u8>(usize::MAX);
        // SAFETY: UUID guard failures and earlier diagnoses prevent UUID reads.
        unsafe {
            for size in [i64::MIN, -1, 1, 31, 32, 33, 35, 36, 37, i64::MAX] {
                for uuid in [ptr::null(), overflow] {
                    assert_eq!(ccc_reply_diagnostic(tags.as_ptr(), 4, uuid, size), -1);
                    assert_eq!(ccc_reply_diagnostic([1, 2, 4].as_ptr(), 3, uuid, size), 2);
                }
            }
            assert_eq!(ccc_reply_diagnostic(tags.as_ptr(), 4, overflow, 0), 6);
        }
    }
}
