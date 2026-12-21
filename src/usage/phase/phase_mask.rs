/// Returns a commentary mask, -1 for invalid arguments or unknown tags, or -2
/// for a rejected message sequence. Each byte describes one physical frame:
/// 0 = unphased message, 1 = valid commentary, 2 = valid final answer,
/// 3 = invalid explicit phase, 4 = nonmessage.
/// No messages, or exclusively unphased messages, return zero. Otherwise all
/// messages must occur at indices 2 through n - 2 and consist of commentary
/// followed by exactly one final answer. Only commentary indices set mask bits.
///
/// # Safety
/// For a non-null pointer, n in 1..=63, and a non-overflowing address range,
/// `tags` must reference `n` readable bytes in one allocation, without concurrent
/// mutation, for the duration of this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_phase_drop_mask(tags: *const u8, n: i64) -> i64 {
    if tags.is_null() || !(1..=63).contains(&n) {
        return -1;
    }
    let len = n as usize;
    if tags.addr().checked_add(len).is_none() {
        return -1;
    }
    // SAFETY: The caller guarantees the allocation and lifetime after the guards.
    let bytes = unsafe { std::slice::from_raw_parts(tags, len) };
    let mut saw_unphased = false;
    let mut saw_phased = false;
    let mut saw_final = false;
    let mut rejected = false;
    let mut mask = 0_i64;

    // Semantic errors must not hide an unknown tag later in the input.
    for (index, &tag) in bytes.iter().enumerate() {
        match tag {
            4 => {}
            0 => saw_unphased = true,
            1 | 2 => {
                saw_phased = true;
                rejected |= index < 2 || index == len - 1 || saw_final;
                if tag == 1 {
                    // len <= 63 guarantees index <= 62, even for rejected input.
                    mask |= 1_i64 << index;
                } else {
                    saw_final = true;
                }
            }
            3 => {
                saw_phased = true;
                rejected = true;
            }
            _ => return -1,
        }
    }

    if !saw_phased {
        0
    } else if saw_unphased || rejected || !saw_final {
        -2
    } else {
        mask
    }
}

#[cfg(test)]
mod tests {
    use super::ccc_phase_drop_mask;

    fn call(tags: &[u8]) -> i64 {
        // SAFETY: The slice supplies immutable readable storage for this call.
        unsafe { ccc_phase_drop_mask(tags.as_ptr(), tags.len() as i64) }
    }

    // A separate, allocating specification: collect messages, validate their
    // positions, then split off the required final answer.
    fn reference(tags: &[u8]) -> i64 {
        if !(1..=63).contains(&tags.len()) || tags.iter().any(|&tag| tag > 4) {
            return -1;
        }
        let messages: Vec<_> = tags
            .iter()
            .copied()
            .enumerate()
            .filter(|&(_, tag)| tag != 4)
            .collect();
        if messages.iter().all(|&(_, tag)| tag == 0) {
            return 0;
        }
        if messages
            .iter()
            .any(|&(index, tag)| index < 2 || index + 1 >= tags.len() || !matches!(tag, 1 | 2))
        {
            return -2;
        }
        match messages.split_last() {
            Some((&(_, 2), prefix)) if prefix.iter().all(|&(_, tag)| tag == 1) => prefix
                .iter()
                .fold(0, |mask, &(index, _)| mask | (1_i64 << index)),
            _ => -2,
        }
    }

    #[test]
    fn exhaustively_matches_reference_for_small_inputs() {
        for len in 1..=6_usize {
            let mut tags = vec![0; len];
            for mut encoded in 0..6_usize.pow(len as u32) {
                for tag in &mut tags {
                    *tag = (encoded % 6) as u8;
                    encoded /= 6;
                }
                assert_eq!(call(&tags), reference(&tags), "{tags:?}");
            }
        }
    }

    #[test]
    fn covers_positions_sequences_and_late_unknown_tags() {
        let cases: &[(&[u8], i64)] = &[
            (&[], -1),
            (&[4], 0),
            (&[0], 0),
            (&[0, 4, 0, 4, 0], 0),
            (&[4, 4, 2, 4], 0),
            (&[4, 2, 4, 4], -2),
            (&[4, 4, 2], -2),
            (&[4, 4, 1, 4, 1, 2, 4], 20),
            (&[4, 4, 1, 4], -2),
            (&[4, 4, 2, 1, 4], -2),
            (&[4, 4, 2, 2, 4], -2),
            (&[0, 4, 2, 4], -2),
            (&[4, 4, 2, 0], -2),
            (&[3], -2),
            (&[3, 4, 255], -1),
            (&[4, 4, 2, 1, 255, 4], -1),
            (&[0, 1, 254], -1),
        ];
        for &(tags, expected) in cases {
            assert_eq!(reference(tags), expected, "reference: {tags:?}");
            assert_eq!(call(tags), expected, "ABI: {tags:?}");
        }
        for unknown in 5..=u8::MAX {
            assert_eq!(call(&[3, 4, unknown]), -1);
        }
    }

    #[test]
    fn handles_maximum_length_and_high_bits() {
        assert_eq!(call(&[0; 63]), 0);
        assert_eq!(call(&[4; 63]), 0);
        assert_eq!(call(&[4; 64]), -1);
        let mut tags = [4; 63];
        tags[61] = 2;
        assert_eq!(call(&tags), 0);
        tags[60] = 1;
        assert_eq!(call(&tags), 1_i64 << 60);
        tags[2..61].fill(1);
        assert_eq!(call(&tags), (1_i64 << 61) - 4);
        assert_eq!(call(&tags), reference(&tags));
        tags[61] = 1;
        tags[62] = 2;
        assert_eq!(call(&tags), -2);
        tags[61] = 2;
        tags[62] = 1;
        assert_eq!(call(&tags), -2);
        tags[62] = 255;
        assert_eq!(call(&tags), -1);
        assert_eq!(call(&tags), reference(&tags));
    }

    #[test]
    fn rejects_invalid_arguments_before_borrowing() {
        let dangling = std::ptr::NonNull::<u8>::dangling().as_ptr();
        for n in [i64::MIN, -1, 0, 64, i64::MAX] {
            // SAFETY: Invalid lengths must return before dereferencing pointers.
            unsafe {
                assert_eq!(ccc_phase_drop_mask(dangling, n), -1);
                assert_eq!(ccc_phase_drop_mask(std::ptr::null(), n), -1);
            }
        }
        for n in [1, 63] {
            // SAFETY: Null and overflowing ranges must return before borrowing.
            unsafe {
                assert_eq!(ccc_phase_drop_mask(std::ptr::null(), n), -1);
                let overflow = std::ptr::without_provenance::<u8>(usize::MAX);
                assert_eq!(ccc_phase_drop_mask(overflow, n), -1);
            }
        }
        let overflow = std::ptr::without_provenance::<u8>(usize::MAX - 62);
        // SAFETY: The exclusive end address overflows, so no borrow is permitted.
        assert_eq!(unsafe { ccc_phase_drop_mask(overflow, 63) }, -1);
    }
}
