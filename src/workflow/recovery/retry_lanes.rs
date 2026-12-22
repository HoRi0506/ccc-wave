const MAX_EVENT: u32 = 10;

enum LaneState {
    Approved,
    Failed,
    Pending,
}

/// Classifies one 16-bit lane of low-nibble-first events, or `None` if malformed.
fn classify_lane(mut lane: u32) -> Option<LaneState> {
    // Exact common words; pending and approved histories exist only here.
    match lane {
        0x7 => return Some(LaneState::Pending),
        0x21 | 0x5431 | 0x546 => return Some(LaneState::Approved),
        0x6 | 0x8..=0xA => return Some(LaneState::Failed),
        _ => {}
    }
    if !matches!(lane & 0xF, 1 | 4 | 6..=10) {
        return None;
    }
    loop {
        let event = lane & 0xF;
        // Reject gaps, unknown codes, and verified reviews immediately.
        if event == 0 || event > MAX_EVENT || matches!(event, 2 | 5) {
            return None;
        }
        lane >>= 4;
        if lane == 0 {
            return matches!(event, 3 | 6 | 8..=10).then_some(LaneState::Failed);
        }
    }
}

/// Returns `approved | (failed << 8)` for `n` lanes, or -1 for any invalid input.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_retry_lanes(n: i64, a: i64, b: i64, c: i64, d: i64) -> i64 {
    if !(3..=8).contains(&n) {
        return -1;
    }
    let mut result = 0;
    for (first_lane, value) in [(0, a), (2, b), (4, c), (6, d)] {
        let Ok(word) = u32::try_from(value) else {
            return -1;
        };
        if matches!(word, 0x0021_0021 | 0x5431_5431 | 0x0546_0546) && first_lane + 1 < n {
            result |= 3_i64 << first_lane;
            continue;
        }
        for (index, lane) in [(first_lane, word & 0xFFFF), (first_lane + 1, word >> 16)] {
            if index >= n {
                if lane != 0 {
                    return -1;
                }
                continue;
            }
            match classify_lane(lane) {
                Some(LaneState::Approved) => result |= 1_i64 << index,
                Some(LaneState::Failed) => result |= 1_i64 << (index + 8),
                Some(LaneState::Pending) => {}
                None => return -1,
            }
        }
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(n: i64, lanes: [i64; 8]) -> i64 {
        let word = |i: usize| lanes[i] | (lanes[i + 1] << 16);
        ccc_retry_lanes(n, word(0), word(2), word(4), word(6))
    }

    fn pending(count: usize) -> [i64; 8] {
        let mut lanes = [0; 8];
        lanes[..count].fill(7);
        lanes
    }

    fn run_first(lane: i64) -> i64 {
        run(3, [lane, 7, 7, 0, 0, 0, 0, 0])
    }

    // Scalar oracle for supported counts and 16-bit test lanes.
    fn scalar(n: i64, lanes: [i64; 8]) -> i64 {
        let mut result = 0;
        for (index, lane) in lanes.into_iter().enumerate() {
            if index >= n as usize {
                if lane != 0 {
                    return -1;
                }
                continue;
            }
            match classify_lane(lane as u32) {
                Some(LaneState::Approved) => result |= 1_i64 << index,
                Some(LaneState::Failed) => result |= 1_i64 << (index + 8),
                Some(LaneState::Pending) => {}
                None => return -1,
            }
        }
        result
    }

    #[test]
    fn approved_pairs_match_scalar() {
        for count in 3..=8 {
            for first in (0..count - 1).step_by(2) {
                let mut lanes = pending(count);
                lanes[first..first + 2].fill(0x21);
                assert_eq!(run(count as i64, lanes), scalar(count as i64, lanes));
            }
        }
    }

    #[test]
    fn approved_pair_preserves_malformed_next_lane() {
        for malformed in [0, 0xB, 0x201, 0x621] {
            let lanes = [0x21, 0x21, malformed, 7, 7, 7, 7, 7];
            assert_eq!(run(8, lanes), scalar(8, lanes));
        }
    }

    #[test]
    fn approved_pair_rejects_odd_tail() {
        for count in [3, 5, 7] {
            let mut lanes = pending(count);
            lanes[count - 1..=count].fill(0x21);
            assert_eq!(run(count as i64, lanes), scalar(count as i64, lanes));
        }
    }

    #[test]
    fn approved_pairs_preserve_other_masks() {
        for lanes in [
            [0x21, 0x21, 6, 7, 0x21, 0x21, 6, 6],
            [6, 7, 0x21, 0x21, 6, 7, 0x21, 0x21],
        ] {
            assert_eq!(run(8, lanes), scalar(8, lanes));
        }
    }

    #[test]
    fn history_patterns_map_to_expected_masks() {
        assert_eq!(run_first(0x7), 0);
        for approved in [0x21, 0x5431, 0x546] {
            assert_eq!(run_first(approved), 1, "{approved:#x}");
        }
        for failed in [0x6, 0x8, 0x9, 0xA, 0x31, 0x67, 0x84, 0x8431] {
            assert_eq!(run_first(failed), 0x100, "{failed:#x}");
        }
    }

    #[test]
    fn malformed_histories_are_rejected() {
        // Empty, gaps, unknown codes, then incomplete or contradictory histories.
        for lane in [0, 0x10, 0x201, 0x6000, 0x6006] {
            assert_eq!(run_first(lane), -1, "{lane:#x}");
        }
        for lane in [0xB, 0xF, 0x6B6, 0xB006, 0xFFFF] {
            assert_eq!(run_first(lane), -1, "{lane:#x}");
        }
        for lane in [0x1, 0x2, 0x3, 0x4, 0x5, 0x77, 0x71, 0x54] {
            assert_eq!(run_first(lane), -1, "{lane:#x}");
        }
        for lane in [0x63, 0x621, 0x656, 0x431, 0x121, 0x6546] {
            assert_eq!(run_first(lane), -1, "{lane:#x}");
        }
    }

    #[test]
    fn every_lane_encoding_has_the_expected_class_totals() {
        let mut counts = [0; 4];
        for lane in 0..=0xFFFF {
            let bucket = match run_first(lane) {
                0 => 0,
                1 => 1,
                0x100 => 2,
                -1 => 3,
                other => panic!("lane {lane:#x} returned {other}"),
            };
            counts[bucket] += 1;
        }
        // Failed: 4 + 7 * 5 + 7 * 8 * 5 + 7 * 8 * 8 * 5 histories of length 1 to 4.
        assert_eq!(counts, [1, 3, 2559, 62973]);
    }

    #[test]
    fn each_lane_sets_its_own_bit_and_extra_lanes_must_be_zero() {
        for (n, count) in (3..=8).zip(3..) {
            assert_eq!(run(n, pending(count)), 0);
            for index in 0..8 {
                let mut lanes = pending(count);
                lanes[index] = 0x21;
                let approved = if index < count { 1 << index } else { -1 };
                assert_eq!(run(n, lanes), approved);
                lanes[index] = 0x6;
                let failed = if index < count { 256 << index } else { -1 };
                assert_eq!(run(n, lanes), failed);
                if index < count {
                    lanes[index] = 0;
                    assert_eq!(run(n, lanes), -1);
                }
            }
        }
    }

    #[test]
    fn mixed_and_full_masks_use_unsigned_high_bits() {
        assert_eq!(run(4, [0x21, 0x31, 0x7, 0x546, 0, 0, 0, 0]), 0x209);
        assert_eq!(run(8, [0x5431; 8]), 0xFF);
        assert_eq!(run(8, [0xAAAA; 8]), 0xFF00);
    }

    #[test]
    fn lane_count_bounds_are_checked() {
        for n in [i64::MIN, -1, 0, 2, 9, i64::MAX] {
            assert_eq!(run(n, pending(3)), -1);
            assert_eq!(run(n, pending(8)), -1);
        }
    }

    #[test]
    fn words_outside_unsigned_32_bits_are_rejected() {
        let valid = 0x7_0007_i64;
        let high = 1_i64 << 32;
        assert_eq!(ccc_retry_lanes(8, valid, valid, valid, valid), 0);
        for index in 0..4 {
            for bad in [valid + high, valid - high, valid | i64::MIN] {
                let mut words = [valid; 4];
                words[index] = bad;
                let [a, b, c, d] = words;
                assert_eq!(ccc_retry_lanes(8, a, b, c, d), -1);
            }
        }
        // An unused word is still validated when its low 32 bits are zero.
        for bad in [high, -high, i64::MIN, -1, i64::MAX] {
            assert_eq!(ccc_retry_lanes(3, valid, 7, 0, bad), -1);
        }
    }
}
