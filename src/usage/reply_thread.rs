use super::checked_bytes;

/// Validates the thread ID of an already rejected reply with exactly one message.
/// Returns 6 for an empty ID without reading, 7 for 32 ASCII hex digits or the
/// canonical dashed 8-4-4-4-12 ASCII hex form, or -1 to defer to legacy fallback.
///
/// # Safety
/// If `size` is 32 or 36 and `uuid` is non-null with a non-overflowing address
/// range, `uuid` must reference `size` readable bytes in one allocation without
/// concurrent mutation during this call. Other inputs do not read `uuid`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_reply_thread(uuid: *const u8, size: i64) -> i64 {
    if size == 0 {
        return 6;
    }
    if size != 32 && size != 36 {
        return -1;
    }
    // SAFETY: The size gate passed; the caller guarantees the buffer when the
    // helper's nullness and address range guards pass.
    let Some(uuid) = (unsafe { checked_bytes(uuid, size, 36) }) else {
        return -1;
    };
    let dashed = size == 36;
    let canonical = uuid.iter().enumerate().all(|(index, &byte)| {
        if dashed && matches!(index, 8 | 13 | 18 | 23) {
            byte == b'-'
        } else {
            byte.is_ascii_hexdigit()
        }
    });
    if canonical { 7 } else { -1 }
}

#[cfg(test)]
mod tests {
    use super::ccc_reply_thread;
    use std::ptr;

    const COMPACT: &[u8] = b"0123456789abcdefABCDEF0123456789";
    const DASHED: &[u8] = b"01234567-89ab-cdef-ABCD-EF0123456789";

    fn thread(uuid: &[u8]) -> i64 {
        // SAFETY: The slice remains readable and immutable throughout the call.
        unsafe { ccc_reply_thread(uuid.as_ptr(), uuid.len() as i64) }
    }

    #[test]
    fn canonical_forms_and_single_byte_mutations() {
        for uuid in [COMPACT, DASHED] {
            assert_eq!(thread(uuid), 7);
            for (index, &original) in uuid.iter().enumerate() {
                for byte in [b'g', b'G', b'-', b' ', b'\n', 0, 0x80, 0xff] {
                    if original != byte {
                        let mut invalid = uuid.to_vec();
                        invalid[index] = byte;
                        assert_eq!(thread(&invalid), -1);
                    }
                }
            }
        }
        for index in [8, 13, 18, 23] {
            let mut digit = DASHED.to_vec();
            digit[index] = b'0';
            assert_eq!(thread(&digit), -1);
        }
        assert_eq!(thread(&COMPACT.to_ascii_lowercase()), 7);
        assert_eq!(thread(&DASHED.to_ascii_uppercase()), 7);
    }

    #[test]
    fn rejected_shapes() {
        for uuid in [
            &b"{01234567-89ab-cdef-abcd-ef0123456789}"[..],
            &b"urn:uuid:01234567-89ab-cdef-abcd-ef0123456789"[..],
            &b"0123456789abcdefABCDEF0123456789abcd"[..],
            &b"01234567-89ab-cdef-abcd-ef012345678"[..],
            &b"01234567-89ab-cdef-abcd-ef012345"[..],
            &b"1234567-89ab-cdef-ABCD-EF01234567890"[..],
            &b"0123456789abcdefABCDEF012345678"[..],
            &b"0123456789abcdefABCDEF01234567890"[..],
        ] {
            assert_eq!(thread(uuid), -1);
        }
    }

    #[test]
    fn size_gate_and_guards_prevent_reads() {
        assert_eq!(thread(b""), 6);
        let overflow = ptr::without_provenance::<u8>(usize::MAX);
        // SAFETY: Size zero, other sizes and failed null or address range guards
        // return before borrowing any pointer.
        unsafe {
            for uuid in [ptr::null(), overflow] {
                assert_eq!(ccc_reply_thread(uuid, 0), 6);
                for size in [i64::MIN, -1, 1, 31, 32, 33, 35, 36, 37, i64::MAX] {
                    assert_eq!(ccc_reply_thread(uuid, size), -1);
                }
            }
            for size in [32, 36] {
                let end = ptr::without_provenance::<u8>(usize::MAX - size as usize + 1);
                assert_eq!(ccc_reply_thread(end, size), -1);
            }
        }
    }
}
