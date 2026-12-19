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
    let mut count = 0;
    let mut position = 0;
    for (index, &tag) in tags.iter().enumerate() {
        match tag {
            0 => {}
            1 => {
                count += 1;
                position = index as i64 + 1;
            }
            _ => return -1,
        }
    }
    if count == 1 { position } else { 0 }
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
    if tags.iter().any(|&tag| tag > 7) {
        return -1;
    }
    if tags.len() < 3 || tags[0] != 1 || tags[1] != 2 {
        return 1;
    }
    let last = tags[tags.len() - 1];
    if last == 4 {
        return 2;
    }
    if last != 3 {
        return 1;
    }
    let mut messages = 0;
    for &tag in &tags[2..tags.len() - 1] {
        match tag {
            5 => {}
            6 => messages += 1,
            _ => return 3,
        }
    }
    match messages {
        0 => return 4,
        1 => {}
        _ => return 5,
    }
    if size == 0 {
        return 6;
    }
    if size != 32 && size != 36 {
        return -1;
    }
    // SAFETY: This path requires the caller's conditional UUID buffer guarantee.
    let Some(uuid) = (unsafe { checked_bytes(uuid, size, 36) }) else {
        return -1;
    };
    for (index, &byte) in uuid.iter().enumerate() {
        let hyphen = size == 36 && matches!(index, 8 | 13 | 18 | 23);
        if if hyphen {
            byte != b'-'
        } else {
            !byte.is_ascii_hexdigit()
        } {
            return -1;
        }
    }
    7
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
