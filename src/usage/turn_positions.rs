const MANY: i64 = 1 << 56;
const WIDE: usize = 64;
const LOW: u64 = 0x0101_0101_0101_0101;

/// Packs at most four ordered 1-based positions into successive 14-bit slots.
/// Five or more matches return MANY, but invalid lengths or tags always win.
/// Inputs of at least 64 tags are validated and scanned a word at a time.
pub(super) fn positions(tags: &[u8]) -> i64 {
    if !(1..=8192).contains(&tags.len()) {
        return -1;
    }
    if tags.len() < WIDE {
        scalar(tags)
    } else {
        chunked(tags)
    }
}

/// Records one 1-based position into the next free slot, if any remain.
fn record(count: &mut usize, packed: &mut i64, position: usize) {
    if *count < 4 {
        *packed |= (position as i64) << (*count * 14);
    }
    *count += 1;
}

/// Byte-at-a-time path; the caller enforces the length bounds.
fn scalar(tags: &[u8]) -> i64 {
    let (mut count, mut packed) = (0, 0);
    for (index, &tag) in tags.iter().enumerate() {
        match tag {
            0 => {}
            1 => record(&mut count, &mut packed, index + 1),
            _ => return -1,
        }
    }
    if count > 4 { MANY } else { packed }
}

/// Rejects non-0/1 bytes per word before use, skips zero words and stops
/// collecting after the fifth match while still validating every byte.
fn chunked(tags: &[u8]) -> i64 {
    let (mut count, mut packed) = (0, 0);
    let words = tags.chunks_exact(8);
    let rest = words.remainder();
    for (block, chunk) in words.enumerate() {
        let mut bytes = [0; 8];
        bytes.copy_from_slice(chunk);
        let mut bits = u64::from_le_bytes(bytes);
        if bits & !LOW != 0 {
            return -1;
        }
        while bits != 0 && count <= 4 {
            let lane = (bits.trailing_zeros() / 8) as usize;
            record(&mut count, &mut packed, block * 8 + lane + 1);
            bits &= bits - 1;
        }
    }
    let base = tags.len() - rest.len();
    for (offset, &tag) in rest.iter().enumerate() {
        match tag {
            0 => {}
            1 if count > 4 => {}
            1 => record(&mut count, &mut packed, base + offset + 1),
            _ => return -1,
        }
    }
    if count > 4 { MANY } else { packed }
}

#[cfg(test)]
mod tests {
    use super::super::ccc_turn_positions;
    use super::{MANY, positions, scalar};
    use std::ptr;

    fn exported(tags: &[u8]) -> i64 {
        // SAFETY: The slice remains readable and immutable throughout the call.
        unsafe { ccc_turn_positions(tags.as_ptr(), tags.len() as i64) }
    }

    fn matches_scalar(tags: &[u8]) {
        let expected = if tags.len() > 8192 { -1 } else { scalar(tags) };
        assert_eq!(positions(tags), expected, "len {}", tags.len());
        assert_eq!(exported(tags), expected, "len {}", tags.len());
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
    fn chunked_boundaries_match_scalar() {
        for len in [63, 64, 65, 1023, 1024, 8191, 8192, 8193] {
            let last = len - 1;
            let sets: [Vec<usize>; 9] = [
                vec![],
                vec![0],
                vec![last],
                vec![0, 7, 8, last],
                vec![1, 9, 17, 62, last],
                (last - 4..=last).collect(),
                (3..len).step_by(97).collect(),
                (1..len).step_by(2).collect(),
                (0..len).collect(),
            ];
            for set in sets {
                let mut tags = vec![0; len];
                for index in set {
                    tags[index] = 1;
                }
                matches_scalar(&tags);
            }
        }
    }

    #[test]
    fn chunked_windows_match_scalar() {
        let mut tags = [0; 70];
        for start in [0, 4, 56, 60] {
            for mask in 0..(1_usize << 10) {
                for (offset, tag) in tags[start..start + 10].iter_mut().enumerate() {
                    *tag = ((mask >> offset) & 1) as u8;
                }
                matches_scalar(&tags);
            }
        }
    }

    #[test]
    fn chunked_invalid_tags_win_after_five_matches() {
        for len in [64, 65, 71, 1024, 8191, 8192] {
            let mut sparse = vec![0; len];
            sparse[..5].fill(1);
            for mut tags in [vec![1; len], sparse] {
                assert_eq!(positions(&tags), MANY);
                for index in [5, 8, len / 8 * 8 - 1, len - 1] {
                    for invalid in [2, 3, 0x11, 0x80, 0xFF] {
                        let previous = tags[index];
                        tags[index] = invalid;
                        assert_eq!(positions(&tags), -1, "len {len} at {index}");
                        assert_eq!(exported(&tags), -1, "len {len} at {index}");
                        tags[index] = previous;
                    }
                }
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
