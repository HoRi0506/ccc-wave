/// Returns the sole completed tag's 1-based position, zero for none/multiple,
/// or -1 if any tag is outside 0/1.
pub(super) fn turn_index(tags: &[u8]) -> i64 {
    if tags.len() < 64 {
        return turn_index_scalar(tags);
    }

    const LOW_BITS: u64 = 0x0101_0101_0101_0101;
    let mut position = 0;
    let mut chunks = tags.chunks_exact(8);
    for (word_index, chunk) in chunks.by_ref().enumerate() {
        let word = u64::from_le_bytes([
            chunk[0], chunk[1], chunk[2], chunk[3], chunk[4], chunk[5], chunk[6], chunk[7],
        ]);
        if word & !LOW_BITS != 0 {
            return -1;
        }
        let completed = word & LOW_BITS;
        if completed == 0 {
            continue;
        }
        if position != 0 || completed & (completed - 1) != 0 {
            return validate_rest(&tags[(word_index + 1) * 8..]);
        }
        position = (word_index * 8 + completed.trailing_zeros() as usize / 8 + 1) as i64;
    }

    let remainder = chunks.remainder();
    let remainder_start = tags.len() - remainder.len();
    for (index, &tag) in remainder.iter().enumerate() {
        match tag {
            0 => {}
            1 if position == 0 => position = (remainder_start + index + 1) as i64,
            1 => return validate_rest(&remainder[index + 1..]),
            _ => return -1,
        }
    }
    position
}

/// After a duplicate completion, only invalid tags can change the result.
fn validate_rest(rest: &[u8]) -> i64 {
    if super::turn_positions::is_binary_tail(rest) {
        0
    } else {
        -1
    }
}

fn turn_index_scalar(tags: &[u8]) -> i64 {
    let mut position = 0;
    for (index, &tag) in tags.iter().enumerate() {
        match tag {
            0 => {}
            1 if position == 0 => position = index as i64 + 1,
            1 => return validate_rest(&tags[index + 1..]),
            _ => return -1,
        }
    }
    position
}

#[cfg(test)]
mod tests {
    use super::turn_index;

    fn oracle(tags: &[u8]) -> i64 {
        if tags.iter().any(|&tag| tag > 1) {
            return -1;
        }
        let positions: Vec<_> = tags
            .iter()
            .enumerate()
            .filter_map(|(index, &tag)| (tag == 1).then_some(index as i64 + 1))
            .collect();
        match positions.as_slice() {
            [position] => *position,
            _ => 0,
        }
    }

    #[test]
    fn exhaustive_short_inputs_match_independent_oracle() {
        for len in 0..=8_u32 {
            for encoded in 0..3_usize.pow(len) {
                let mut remaining = encoded;
                let mut tags = vec![0; len as usize];
                for tag in &mut tags {
                    *tag = (remaining % 3) as u8;
                    remaining /= 3;
                }
                assert_eq!(turn_index(&tags), oracle(&tags), "{tags:?}");
            }
        }
    }

    #[test]
    fn maximum_length_none_single_and_duplicates() {
        let mut tags = [0; 8192];
        assert_eq!(turn_index(&tags), 0);
        tags[8191] = 1;
        assert_eq!(turn_index(&tags), 8192);
        tags[0] = 1;
        assert_eq!(turn_index(&tags), 0);
        tags[8191] = 0;
        assert_eq!(turn_index(&tags), 1);
        tags[1] = 1;
        assert_eq!(turn_index(&tags), 0);
    }

    #[test]
    fn maximum_length_early_duplicates_validate_last_tag() {
        let mut tags = [0; 8192];
        tags[0] = 1;
        tags[1] = 1;
        assert_eq!(turn_index(&tags), 0);
        for invalid in [2, u8::MAX] {
            tags[8191] = invalid;
            assert_eq!(turn_index(&tags), -1);
        }
    }

    #[test]
    fn maximum_length_invalid_tags_always_win() {
        for invalid in [2, u8::MAX] {
            for index in [0, 1, 4096, 8191] {
                let mut tags = [0; 8192];
                tags[2] = 1;
                tags[3] = 1;
                tags[index] = invalid;
                assert_eq!(turn_index(&tags), -1);
            }
            let mut tags = [0; 8192];
            tags[0] = 1;
            tags[8191] = invalid;
            assert_eq!(turn_index(&tags), -1);
            tags[0] = 0;
            assert_eq!(turn_index(&tags), -1);
        }
    }

    #[test]
    fn boundary_lengths_and_positions_match_oracle() {
        for len in [63, 64, 65, 71, 72, 73, 8191, 8192] {
            let mut tags = vec![0; len];
            assert_eq!(turn_index(&tags), oracle(&tags), "zeroes, len={len}");
            tags.fill(1);
            assert_eq!(turn_index(&tags), oracle(&tags), "ones, len={len}");
            tags.fill(0);
            for index in [0, 1, 7, 8, 15, 16, len / 2, len - 8, len - 2, len - 1] {
                tags[index] = 1;
                assert_eq!(turn_index(&tags), oracle(&tags), "len={len}, index={index}");
                tags[index] = 0;
            }
            for (first, second) in [
                (0, 1),
                (6, 7),
                (7, 8),
                (8, 15),
                (8, 16),
                (len / 2, len / 2 + 1),
                (len - 2, len - 1),
            ] {
                tags[first] = 1;
                tags[second] = 1;
                assert_eq!(
                    turn_index(&tags),
                    oracle(&tags),
                    "len={len}, pair={first}/{second}"
                );
                for index in [0, len / 2, len - 1] {
                    let saved = tags[index];
                    tags[index] = 2;
                    assert_eq!(
                        turn_index(&tags),
                        oracle(&tags),
                        "len={len}, invalid={index}"
                    );
                    tags[index] = saved;
                }
                tags.fill(0);
            }
        }
    }

    #[test]
    fn duplicate_words_validate_remaining_tags() {
        for len in [64, 65, 71, 72, 73, 8192] {
            let pairs = [(3, 5), (3, 12), (7, 8), (0, len - 1), (9, len - 9)];
            for (first, second) in pairs {
                for invalid in [first + 1, second + 1, len / 2, len - 1, len] {
                    let mut tags = vec![0; len];
                    tags[first] = 1;
                    tags[second] = 1;
                    if invalid < len && invalid != first && invalid != second {
                        tags[invalid] = 2;
                    }
                    let label = format!("len={len}, pair={first}/{second}, invalid={invalid}");
                    assert_eq!(turn_index(&tags), oracle(&tags), "{label}");
                }
            }
        }
    }

    fn check_invalid_values(tags: &mut [u8], index: usize) {
        let saved = tags[index];
        for invalid in 2..=u8::MAX {
            tags[index] = invalid;
            assert_eq!(
                turn_index(tags),
                oracle(tags),
                "len={}, index={index}, invalid={invalid}",
                tags.len()
            );
        }
        tags[index] = saved;
    }

    #[test]
    fn every_invalid_value_in_each_lane_and_remainder_matches_oracle() {
        for len in [63, 64, 65, 71, 72, 73, 8191, 8192] {
            let mut tags = vec![0; len];
            tags[0] = 1;
            tags[1] = 1;
            for start in [0, (len / 16) * 8, (len / 8 - 1) * 8] {
                for lane in 0..8 {
                    check_invalid_values(&mut tags, start + lane);
                }
            }
            for index in len / 8 * 8..len {
                check_invalid_values(&mut tags, index);
            }
        }
    }
}
