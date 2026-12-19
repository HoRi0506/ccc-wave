const MAX_TAGS: usize = 8192;

/// Selects among agent_message occurrences already classified by the caller.
/// Tags are 0 (absent phase), 1 (commentary), 2 (final_answer), and 3 (invalid).
/// Returns 0 for no filtering, a positive 1-based final occurrence index,
/// -2 for a rejected sequence, or -1 when Python must handle the input.
/// This function neither parses nor validates JSON.
///
/// # Safety
/// For non-null pointers, accepted lengths, and non-overflowing address ranges,
/// `tags` must reference `n` readable bytes in one allocation, without concurrent
/// mutation, for the duration of this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_message_phase(tags: *const u8, n: i64) -> i64 {
    if tags.is_null() || !(1..=MAX_TAGS as i64).contains(&n) {
        return -1;
    }
    let Ok(len) = usize::try_from(n) else {
        return -1;
    };
    if len > isize::MAX as usize || tags.addr().checked_add(len).is_none() {
        return -1;
    }
    // SAFETY: The caller guarantees the allocation and lifetime after these guards.
    let tags = unsafe { std::slice::from_raw_parts(tags, len) };
    select_phase(tags)
}

fn select_phase(tags: &[u8]) -> i64 {
    if !(1..=MAX_TAGS).contains(&tags.len()) {
        return -1;
    }
    let mut unphased_count = 0;
    let mut final_index = 0;
    let mut rejected = false;
    for (index, &tag) in tags.iter().enumerate() {
        match tag {
            0 => unphased_count += 1,
            1 => rejected |= final_index != 0,
            2 => {
                rejected |= final_index != 0;
                final_index = index as i64 + 1;
            }
            3 => rejected = true,
            // Keep scanning defined tags after rejection so unknown tags win.
            _ => return -1,
        }
    }
    if unphased_count == tags.len() {
        0
    } else if rejected || unphased_count != 0 || final_index == 0 {
        -2
    } else {
        final_index
    }
}

#[cfg(test)]
mod tests {
    use super::{MAX_TAGS, ccc_message_phase, select_phase};

    fn assert_selection(tags: &[u8], expected: i64) {
        assert_eq!(select_phase(tags), expected, "pure: {tags:?}");
        // SAFETY: The slice is readable and remains alive and unmodified.
        let actual = unsafe { ccc_message_phase(tags.as_ptr(), tags.len() as i64) };
        assert_eq!(actual, expected, "ABI: {tags:?}");
    }

    #[test]
    fn all_unphased_occurrences_disable_filtering() {
        let tags = [0; MAX_TAGS];
        for len in [1, 2, 7, MAX_TAGS - 1, MAX_TAGS] {
            assert_selection(&tags[..len], 0);
        }
    }

    #[test]
    fn selects_the_sole_final_after_commentary() {
        assert_selection(&[2], 1);
        assert_selection(&[1, 2], 2);
        assert_selection(&[1, 1, 2], 3);
        let mut tags = [1; MAX_TAGS];
        assert_selection(&tags, -2);
        tags[MAX_TAGS - 1] = 2;
        assert_selection(&tags, MAX_TAGS as i64);
    }

    #[test]
    fn rejects_mixed_missing_invalid_and_misordered_phases() {
        let cases: &[&[u8]] = &[
            &[1],
            &[1, 1],
            &[3],
            &[0, 1],
            &[1, 0],
            &[0, 2],
            &[2, 0],
            &[1, 0, 2],
            &[0, 1, 2],
            &[2, 1],
            &[2, 2],
            &[1, 2, 2],
            &[1, 2, 1],
            &[3, 2],
            &[2, 3],
            &[0, 3, 0],
        ];
        for &tags in cases {
            assert_selection(tags, -2);
        }
    }

    #[test]
    fn every_unknown_tag_outranks_rejection_at_any_position() {
        for tag in 4..=u8::MAX {
            assert_selection(&[tag], -1);
            assert_selection(&[tag, 2, 2], -1);
            assert_selection(&[1, tag, 2], -1);
            assert_selection(&[0, tag, 2], -1);
            assert_selection(&[3, tag], -1);
            assert_selection(&[2, 2, tag], -1);
            assert_selection(&[0, 1, 2, tag], -1);
        }
    }

    #[test]
    fn rejects_empty_and_oversized_inputs() {
        assert_selection(&[], -1);
        assert_selection(&[0; MAX_TAGS + 1], -1);
        let byte = 0u8;
        for n in [i64::MIN, -1, 0, MAX_TAGS as i64 + 1, i64::MAX] {
            // SAFETY: Rejected lengths return before accessing the pointer.
            assert_eq!(unsafe { ccc_message_phase(&byte, n) }, -1);
        }
    }

    #[test]
    fn rejects_null_and_overflowing_address_ranges() {
        for n in [i64::MIN, 0, 1, MAX_TAGS as i64, i64::MAX] {
            // SAFETY: Null pointers return before any memory access.
            assert_eq!(unsafe { ccc_message_phase(std::ptr::null(), n) }, -1);
        }
        for n in [1, 2, MAX_TAGS as i64] {
            let tags = std::ptr::without_provenance::<u8>(usize::MAX);
            // SAFETY: Each address range overflows and is rejected before access.
            assert_eq!(unsafe { ccc_message_phase(tags, n) }, -1);
        }
    }
}
