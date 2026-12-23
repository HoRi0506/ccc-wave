/// Handles the explicitly tagged pair encodings.
pub(super) fn plan(lo: i64, hi: i64, a: i64, b: i64, c: i64, d: i64) -> i64 {
    if !(1..=3).contains(&lo) || c != 0 || !(0..=i64::from(u32::MAX)).contains(&a) {
        return -1;
    }
    match d {
        659 if hi == 0 && b == 0 => {}
        661 if (0..=15).contains(&hi) && (0..=15).contains(&b) => {}
        _ => return -1,
    }

    let left_word = (a & 0xFFFF) as u16;
    let right_word = (a >> 16) as u16;
    let Some(left) = status(left_word) else {
        return -1;
    };
    let Some(right) = status(right_word) else {
        return -1;
    };

    if d == 661 {
        return if lo & 1 != 0 && left.0 && (right_word == 7 || right.1) && b == 0 {
            1
        } else if lo & 2 != 0 && right.0 && (left_word == 7 || left.1) && hi == 0 {
            2
        } else {
            0
        };
    }

    if lo & 1 != 0 && left.0 && right.1 {
        1 | (2 << 8)
    } else if lo & 2 != 0 && right.0 && left.1 {
        2 | (1 << 8)
    } else {
        0
    }
}

/// Returns (approved, denied), validating every occupied history nibble.
fn status(word: u16) -> Option<(bool, bool)> {
    let mut rest = word;
    let mut work = false;
    let mut verified = false;
    let mut last = 0;
    while rest != 0 {
        let event = rest & 0xF;
        // Zero inside an occupied history is a gap, not padding.
        if !(1..=10).contains(&event) {
            return None;
        }
        work |= matches!(event, 1 | 4 | 6 | 7 | 8 | 9 | 10);
        verified |= matches!(event, 2 | 5);
        last = event;
        rest >>= 4;
    }

    let approved = matches!(word, 0x21 | 0x5431 | 0x546);
    let denied = work && !verified && matches!(last, 3 | 6 | 8 | 9 | 10);
    Some((approved, denied))
}

#[cfg(test)]
mod tests {
    use super::super::ccc_retry_plan;

    fn pack(left: u16, right: u16) -> i64 {
        i64::from(left) | (i64::from(right) << 16)
    }

    fn pair(group: i64, histories: i64) -> i64 {
        ccc_retry_plan(2, group, 0, histories, 0, 0, 659)
    }

    fn interrupted(group: i64, a: i64, hi: i64, b: i64) -> i64 {
        ccc_retry_plan(2, group, hi, a, b, 0, 661)
    }

    #[test]
    fn interrupted_approvals_carry_pending_or_denied_in_either_position() {
        for approved in [0x21, 0x5431, 0x546] {
            for other in [7, 0x31, 0x34, 6, 8, 9, 10, 0x371, 0xAAA1] {
                let left = pack(approved, other);
                let right = pack(other, approved);
                for group in [1, 3] {
                    assert_eq!(interrupted(group, left, 15, 0), 1);
                }
                for group in [2, 3] {
                    assert_eq!(interrupted(group, right, 0, 15), 2);
                }
                assert_eq!(interrupted(2, left, 0, 0), 0);
                assert_eq!(interrupted(1, right, 0, 0), 0);
            }
        }
    }

    #[test]
    fn interrupted_reuse_requires_exact_pending_or_denied_and_absent_files() {
        for word in [0, 1, 2, 3, 4, 5, 0x71, 0x17, 0x77, 0x21, 0x5431, 0x546] {
            assert_eq!(interrupted(3, pack(0x21, word), 0, 0), 0);
            assert_eq!(interrupted(3, pack(word, 0x21), 0, 0), 0);
        }
        for other in [7, 6] {
            for mask in 1..=15 {
                assert_eq!(interrupted(3, pack(0x21, other), 0, mask), 0);
                assert_eq!(interrupted(3, pack(other, 0x21), mask, 0), 0);
            }
        }
    }

    #[test]
    fn interrupted_inputs_are_validated_without_truncation() {
        let a = pack(0x21, 7);
        for invalid in [i64::MIN, -1, 16, 1_i64 << 32, i64::MAX] {
            assert_eq!(interrupted(1, a, invalid, 0), -1);
            assert_eq!(interrupted(1, a, 0, invalid), -1);
        }
        for invalid in [i64::MIN, -1, 1_i64 << 32, i64::MAX] {
            assert_eq!(interrupted(1, invalid, 0, 0), -1);
        }
        for group in [i64::MIN, -1, 0, 4, i64::MAX] {
            assert_eq!(interrupted(group, a, 0, 0), -1);
        }
        for word in [0x10, 0x101, 0x1001, 0xA001, 0xFFFF, 0xB] {
            assert_eq!(interrupted(3, pack(0x21, word), 0, 0), -1);
            assert_eq!(interrupted(3, pack(word, 0x21), 0, 0), -1);
        }
        for tag in [i64::MIN, -1, 0, 658, 660, 662, i64::MAX] {
            assert_eq!(ccc_retry_plan(2, 1, 0, a, 0, 0, tag), -1);
        }
        for reserved in [i64::MIN, -1, 1, i64::MAX] {
            assert_eq!(ccc_retry_plan(2, 1, 0, a, 0, reserved, 661), -1);
        }
    }

    #[test]
    fn approved_forms_carry_against_each_denied_terminal_in_either_position() {
        for approved in [0x21, 0x5431, 0x546] {
            for denied in [0x31, 0x34, 6, 8, 9, 10, 0x371, 0xAAA1] {
                let left = pack(approved, denied);
                let right = pack(denied, approved);
                for group in [1, 3] {
                    assert_eq!(pair(group, left), 0x201);
                }
                for group in [2, 3] {
                    assert_eq!(pair(group, right), 0x102);
                }
                assert_eq!(pair(2, left), 0);
                assert_eq!(pair(1, right), 0);
            }
        }
    }

    #[test]
    fn repairing_the_denied_lane_leaves_both_verified_without_pair_carry() {
        assert_eq!(pair(1, pack(0x21, 0x31)), 0x201);
        assert_eq!(pair(1, pack(0x21, 0x5431)), 0);
        assert_eq!(pair(2, pack(0x31, 0x21)), 0x102);
        assert_eq!(pair(2, pack(0x5431, 0x21)), 0);
        for left in [0x21, 0x5431, 0x546] {
            for right in [0x21, 0x5431, 0x546] {
                for group in 1..=3 {
                    assert_eq!(pair(group, pack(left, right)), 0);
                }
            }
        }
    }

    #[test]
    fn empty_pending_and_verified_histories_block_pair_carry() {
        let blocked = [
            0, 1, 2, 3, 4, 5, 7, 0x71, 0x41, 0x321, 0x351, 0x621, 0x651, 0x821, 0x851, 0x921,
            0x951, 0xA21, 0xA51,
        ];
        for word in blocked {
            for group in 1..=3 {
                assert_eq!(pair(group, pack(0x21, word)), 0);
                assert_eq!(pair(group, pack(word, 0x21)), 0);
            }
        }
        assert_eq!(pair(3, 0), 0);
        assert_eq!(pair(3, pack(6, 8)), 0);
        assert_eq!(pair(3, pack(0xAAAA, 0xAAAA)), 0);
        // Ending in an approval event alone does not establish approval.
        assert_eq!(pair(1, pack(2, 6)), 0);
        assert_eq!(pair(1, pack(5, 6)), 0);
        assert_eq!(pair(1, pack(0x521, 6)), 0);
    }

    #[test]
    fn malformed_histories_are_rejected_in_both_lanes_before_selection() {
        for word in [0x10, 0x101, 0x1001, 0xA001, 0xFFFF] {
            for group in 1..=3 {
                assert_eq!(pair(group, pack(word, 0x21)), -1);
                assert_eq!(pair(group, pack(0x21, word)), -1);
                assert_eq!(pair(group, pack(word, 0)), -1);
                assert_eq!(pair(group, pack(0, word)), -1);
            }
        }
        for code in 11_u16..=15 {
            for shift in [0, 4, 8, 12] {
                let word = match shift {
                    0 => code,
                    4 => (code << 4) | 1,
                    8 => (code << 8) | 0x11,
                    _ => (code << 12) | 0x111,
                };
                assert_eq!(pair(3, pack(word, 0x21)), -1);
                assert_eq!(pair(3, pack(0x21, word)), -1);
            }
        }
    }

    #[test]
    fn invalid_groups_and_unsigned_history_bounds_are_rejected() {
        let a = pack(0x21, 6);
        for group in [i64::MIN, -1, 0, 4, 255, 1_i64 << 32, i64::MAX] {
            assert_eq!(pair(group, a), -1);
        }
        for invalid in [i64::MIN, -1, 1_i64 << 32, i64::MAX] {
            assert_eq!(pair(1, invalid), -1);
        }
    }

    #[test]
    fn all_reserved_fields_and_the_exact_tag_are_required() {
        let a = pack(0x21, 6);
        for invalid in [i64::MIN, -1, 1, 1_i64 << 32, i64::MAX] {
            assert_eq!(ccc_retry_plan(2, 1, invalid, a, 0, 0, 659), -1);
            assert_eq!(ccc_retry_plan(2, 1, 0, a, invalid, 0, 659), -1);
            assert_eq!(ccc_retry_plan(2, 1, 0, a, 0, invalid, 659), -1);
        }
        for tag in [i64::MIN, -1, 0, 658, 660, 1_i64 << 32, i64::MAX] {
            assert_eq!(ccc_retry_plan(2, 1, 0, a, 0, 0, tag), -1);
        }
        assert_eq!(ccc_retry_plan(2, 0, 0, a, 0, 0, 0), -1);
    }
}
