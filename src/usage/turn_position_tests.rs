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
        let mut late = sparse.clone();
        late[4] = 0;
        late[len - 3] = 1;
        for mut tags in [vec![1; len], sparse, late] {
            assert_eq!(positions(&tags), MANY);
            for index in [5, 8, 9, 15, len / 2, len / 8 * 8 - 1, len - 2, len - 1] {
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
fn remainder_four_and_five_matches_with_invalid_tags() {
    for len in [65, 68, 71, 1031, 8191] {
        let base = len / 8 * 8;
        let mut tags = vec![0; len];
        for index in [0, 9, base - 1, len - 1] {
            tags[index] = 1;
        }
        let expected = 1 | (10 << 14) | ((base as i64) << 28) | ((len as i64) << 42);
        assert_eq!(positions(&tags), expected, "len {len}");
        assert_eq!(exported(&tags), expected, "len {len}");
        tags[3] = 1;
        assert_eq!(positions(&tags), MANY, "len {len}");
        assert_eq!(exported(&tags), MANY, "len {len}");
        for index in base..len {
            for invalid in [2, 0x80, 0xFF] {
                let previous = tags[index];
                tags[index] = invalid;
                assert_eq!(positions(&tags), -1, "len {len} at {index}");
                assert_eq!(exported(&tags), -1, "len {len} at {index}");
                tags[index] = previous;
            }
        }
    }
}

#[test]
fn remainder_only_matches_and_invalid_tags() {
    for len in 64..=71 {
        let mut tags = vec![0; len];
        tags[64..].fill(1);
        let found = len - 64;
        let slots = (0..found).map(|s| ((65 + s) as i64) << (s * 14));
        let expected: i64 = if found > 4 { MANY } else { slots.sum() };
        assert_eq!(positions(&tags), expected, "len {len}");
        assert_eq!(exported(&tags), expected, "len {len}");
        matches_scalar(&tags);
        for index in 64..len {
            let previous = tags[index];
            tags[index] = 2;
            assert_eq!(positions(&tags), -1, "len {len} at {index}");
            assert_eq!(exported(&tags), -1, "len {len} at {index}");
            tags[index] = previous;
        }
    }
}

#[test]
fn fifth_match_in_last_word_checks_remainder() {
    for len in 65..=71 {
        let mut tags = vec![0; len];
        tags[59..64].fill(1);
        assert_eq!(positions(&tags), MANY, "len {len}");
        assert_eq!(exported(&tags), MANY, "len {len}");
        for index in 64..len {
            tags[index] = 3;
            assert_eq!(positions(&tags), -1, "len {len} at {index}");
            assert_eq!(exported(&tags), -1, "len {len} at {index}");
            tags[index] = 0;
        }
        tags[60] = 0x11;
        assert_eq!(positions(&tags), -1, "len {len}");
        tags[60] = 1;
        tags[58] = 1;
        tags[63] = 0;
        tags[len - 1] = 1;
        assert_eq!(positions(&tags), MANY, "len {len}");
        matches_scalar(&tags);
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
