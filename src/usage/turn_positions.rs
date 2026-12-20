const MANY: i64 = 1 << 56;

/// Packs at most four ordered 1-based positions into successive 14-bit slots.
/// Five or more matches return MANY, but invalid lengths or tags always win.
pub(super) fn positions(tags: &[u8]) -> i64 {
    if !(1..=8192).contains(&tags.len()) {
        return -1;
    }
    let mut count = 0;
    let mut packed = 0;
    for (index, &tag) in tags.iter().enumerate() {
        match tag {
            0 => {}
            1 => {
                if count < 4 {
                    packed |= ((index + 1) as i64) << (count * 14);
                }
                count += 1;
            }
            _ => return -1,
        }
    }
    if count > 4 { MANY } else { packed }
}

#[cfg(test)]
mod tests {
    use super::super::ccc_turn_positions;
    use super::{MANY, positions};
    use std::ptr;

    fn exported(tags: &[u8]) -> i64 {
        // SAFETY: The slice remains readable and immutable throughout the call.
        unsafe { ccc_turn_positions(tags.as_ptr(), tags.len() as i64) }
    }

    #[test]
    fn length_bounds_and_no_matches() {
        assert_eq!(positions(&[]), -1);
        assert_eq!(positions(&[0]), 0);
        assert_eq!(positions(&[0; 8192]), 0);
        assert_eq!(positions(&[0; 8193]), -1);
        assert_eq!(positions(&[1; 8193]), -1);
    }

    #[test]
    fn packs_ordered_one_based_positions() {
        for (tags, expected) in [
            (&[1][..], 1),
            (&[0, 1, 0][..], 2),
            (&[1, 0, 1][..], 1 | (3 << 14)),
            (&[1, 1, 1][..], 1 | (2 << 14) | (3 << 28)),
            (&[1, 1, 1, 1][..], 1 | (2 << 14) | (3 << 28) | (4 << 42)),
            (&[1, 1, 1, 1, 1][..], MANY),
        ] {
            assert_eq!(positions(tags), expected);
            assert_eq!(exported(tags), expected);
        }
        let mut tags = [0; 8192];
        tags[8191] = 1;
        assert_eq!(positions(&tags), 8192);
        assert_eq!(exported(&tags), 8192);
        for index in [0, 1, 4095] {
            tags[index] = 1;
        }
        let expected = 1 | (2 << 14) | (4096 << 28) | (8192_i64 << 42);
        assert_eq!(positions(&tags), expected);
        assert_eq!(exported(&tags), expected);
        assert_eq!(expected >> 56, 0);
    }

    #[test]
    fn invalid_tags_win_even_after_five_matches() {
        assert_eq!(positions(&[1; 8192]), MANY);
        assert_eq!(exported(&[1; 8192]), MANY);
        let mut tags = [0; 8192];
        tags[..5].fill(1);
        assert_eq!(positions(&tags), MANY);
        for invalid in 2..=u8::MAX {
            for index in [0, 5, 8191] {
                let previous = tags[index];
                tags[index] = invalid;
                assert_eq!(positions(&tags), -1);
                assert_eq!(exported(&tags), -1);
                tags[index] = previous;
            }
            assert_eq!(positions(&[invalid]), -1);
            assert_eq!(positions(&[1, 1, 1, 1, 1, invalid]), -1);
        }
    }

    #[test]
    fn small_patterns_match_independent_reference() {
        for len in 1..=10 {
            for mask in 0..(1_usize << len) {
                let tags: Vec<u8> = (0..len).map(|i| ((mask >> i) & 1) as u8).collect();
                let found: Vec<_> = tags
                    .iter()
                    .enumerate()
                    .filter(|&(_, &tag)| tag == 1)
                    .map(|(index, _)| (index + 1) as i64)
                    .collect();
                let expected = if found.len() > 4 {
                    MANY
                } else {
                    found
                        .iter()
                        .enumerate()
                        .map(|(slot, &index)| index << (slot * 14))
                        .sum()
                };
                assert_eq!(positions(&tags), expected);
                assert_eq!(exported(&tags), expected);
            }
        }
    }

    #[test]
    fn invalid_abi_buffers_are_not_read() {
        let byte = 1;
        let overflow = ptr::without_provenance::<u8>(usize::MAX);
        // SAFETY: Each call fails a guard before borrowing its pointer.
        unsafe {
            for n in [i64::MIN, -1, 0, 8193, i64::MAX] {
                assert_eq!(ccc_turn_positions(&byte, n), -1);
                assert_eq!(ccc_turn_positions(ptr::null(), n), -1);
            }
            for tags in [ptr::null(), overflow] {
                for n in [1, 1024, 8192] {
                    assert_eq!(ccc_turn_positions(tags, n), -1);
                }
            }
        }
    }
}
