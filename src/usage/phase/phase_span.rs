/// Validates dense phased responses: 4 is nonmessage, 1 commentary, 2 final.
/// Returns -1 for invalid input, 0 for fragmented commentary, or a packed span:
/// the first commentary index in the high 32 bits and its exclusive end below.
/// Nonmessage gaps before the final do not affect the commentary span.
///
/// # Safety
/// For non-null pointers, accepted lengths, and non-overflowing address ranges,
/// `tags` must reference `n` readable bytes in one allocation, without concurrent
/// mutation, for the duration of this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_phase_span(tags: *const u8, n: i64) -> i64 {
    if tags.is_null() || !(1..=65_536).contains(&n) {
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
    let mut first = None;
    let mut last = 0;
    let mut messages = 0;
    let mut seen_final = false;
    let mut fragmented = false;

    for (index, &tag) in tags.iter().enumerate() {
        if tag == 4 {
            continue;
        }
        if !matches!(tag, 1 | 2) || index < 2 || index + 1 == len {
            return -1;
        }
        messages += 1;
        if messages > 8192 || seen_final {
            return -1;
        }
        if tag == 1 {
            if first.is_some() {
                fragmented |= index != last + 1;
            } else {
                first = Some(index);
            }
            last = index;
        } else {
            seen_final = true;
        }
    }

    let Some(first) = first else {
        return -1;
    };
    if !seen_final {
        return -1;
    }
    if fragmented {
        0
    } else {
        ((first as i64) << 32) | (last + 1) as i64
    }
}

#[cfg(test)]
mod tests {
    use super::ccc_phase_span;

    fn call(tags: &[u8]) -> i64 {
        // SAFETY: The borrowed slice is readable and unchanged throughout the call.
        unsafe { ccc_phase_span(tags.as_ptr(), tags.len() as i64) }
    }

    fn reference(tags: &[u8]) -> i64 {
        if !(1..=65_536).contains(&tags.len()) || tags.iter().any(|&tag| !matches!(tag, 1 | 2 | 4))
        {
            return -1;
        }
        let messages: Vec<_> = tags
            .iter()
            .enumerate()
            .filter(|(_, tag)| **tag != 4)
            .map(|(index, &tag)| (index, tag))
            .collect();
        if !(2..=8192).contains(&messages.len())
            || messages
                .iter()
                .any(|&(index, _)| index < 2 || index + 1 == tags.len())
        {
            return -1;
        }
        let comments = &messages[..messages.len() - 1];
        if messages[messages.len() - 1].1 != 2 || comments.iter().any(|&(_, tag)| tag != 1) {
            return -1;
        }
        if comments.windows(2).any(|pair| pair[1].0 != pair[0].0 + 1) {
            0
        } else {
            ((comments[0].0 as i64) << 32) | (comments[comments.len() - 1].0 + 1) as i64
        }
    }

    #[test]
    fn exhaustive_small_sequences_match_reference() {
        const ALPHABET: [u8; 5] = [0, 1, 2, 4, 255];
        for len in 0..=7u32 {
            let mut tags = vec![4; len as usize];
            for mut code in 0..ALPHABET.len().pow(len) {
                for tag in &mut tags {
                    *tag = ALPHABET[code % ALPHABET.len()];
                    code /= ALPHABET.len();
                }
                assert_eq!(call(&tags), reference(&tags), "{tags:?}");
            }
        }
    }

    #[test]
    fn rejects_every_other_tag() {
        for tag in 0..=u8::MAX {
            if !matches!(tag, 1 | 2 | 4) {
                assert_eq!(call(&[4, 4, tag, 1, 2, 4]), -1, "tag {tag}");
                assert_eq!(call(&[4, 4, 1, tag, 4]), -1, "tag {tag}");
            }
        }
    }

    #[test]
    fn final_gap_does_not_fragment_commentary() {
        assert_eq!(call(&[4, 4, 1, 1, 4, 4, 2, 4]), (2i64 << 32) | 4);
        assert_eq!(call(&[4, 4, 1, 4, 1, 4, 2, 4]), 0);
        assert_eq!(call(&[4, 4, 1, 4, 1, 2, 2, 4]), -1);
        assert_eq!(call(&[4, 4, 1, 4, 1, 2, 1, 4]), -1);
        assert_eq!(call(&[4, 4, 1, 4, 1, 4, 4, 4]), -1);
    }

    #[test]
    fn guards_pointers_and_lengths_before_reading() {
        for n in [i64::MIN, -1, 0, 1, 65_536, 65_537, i64::MAX] {
            // SAFETY: Null pointers are rejected without reading memory.
            assert_eq!(unsafe { ccc_phase_span(std::ptr::null(), n) }, -1);
        }
        let dangling = std::ptr::NonNull::<u8>::dangling().as_ptr();
        for n in [i64::MIN, -1, 0, 65_537, i64::MAX] {
            // SAFETY: Rejected lengths prevent access to the dangling pointer.
            assert_eq!(unsafe { ccc_phase_span(dangling, n) }, -1);
        }
        for (address, n) in [(usize::MAX, 1), (usize::MAX - 1, 2)] {
            let tags = std::ptr::without_provenance::<u8>(address);
            // SAFETY: Address overflow is rejected before constructing a slice.
            assert_eq!(unsafe { ccc_phase_span(tags, n) }, -1);
        }
        assert_eq!(call(&[]), -1);
        assert_eq!(call(&[4]), -1);
    }

    #[test]
    fn message_count_includes_final() {
        for count in [8192usize, 8193] {
            let mut tags = vec![1; count + 3];
            tags[..2].fill(4);
            tags[count + 1] = 2;
            tags[count + 2] = 4;
            let expected = if count == 8192 {
                (2i64 << 32) | (count + 1) as i64
            } else {
                -1
            };
            assert_eq!(call(&tags), expected);
            assert_eq!(reference(&tags), expected);
        }
    }

    #[test]
    fn frame_count_bounds_and_high_indices() {
        let mut tags = vec![4; 65_536];
        tags[65_533] = 1;
        tags[65_534] = 2;
        assert_eq!(call(&tags), (65_533i64 << 32) | 65_534);
        tags[2] = 1;
        assert_eq!(call(&tags), 0);
        tags[65_533] = 4;
        assert_eq!(call(&tags), (2i64 << 32) | 3);
        tags.push(4);
        assert_eq!(call(&tags), -1);
    }
}
