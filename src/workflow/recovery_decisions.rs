use super::{valid_flags, valid_mask};

#[unsafe(no_mangle)]
pub extern "C" fn ccc_reuse_lane(lane: i64, first_mask: i64, pending: i64, denied: i64) -> i64 {
    if !(1..=2).contains(&lane)
        || !(1..=3).contains(&first_mask)
        || !valid_flags(&[pending, denied])
    {
        return -1;
    }
    if (pending == 1 || denied == 1) && first_mask & (1_i64 << (lane - 1)) != 0 {
        lane
    } else {
        0
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_child_count(width: i64, mask: i64) -> i64 {
    if !(1..=32).contains(&width) {
        return -1;
    }
    let limit = (1_i64 << width) - 1;
    if !valid_mask(mask, limit) {
        return -1;
    }
    i64::from(mask.count_ones())
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_child_pending(leases: i64, live: i64) -> i64 {
    if leases < 0 || !valid_flags(&[live]) {
        return -1;
    }
    i64::from(leases > 0 || live == 1)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_handoff_guard(front: i64, valid: i64, same: i64) -> i64 {
    if !valid_flags(&[front, valid, same]) {
        return -1;
    }
    i64::from(front == 1 && valid == 1 && same == 1)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reuse_lane_checks_every_valid_combination() {
        for lane in 1..=2 {
            for first_mask in 1..=3 {
                for pending in 0..=1 {
                    for denied in 0..=1 {
                        let selected = match lane {
                            1 => first_mask == 1 || first_mask == 3,
                            2 => first_mask == 2 || first_mask == 3,
                            _ => unreachable!(),
                        };
                        let expected = if selected && pending + denied > 0 {
                            lane
                        } else {
                            0
                        };
                        assert_eq!(ccc_reuse_lane(lane, first_mask, pending, denied), expected);
                    }
                }
            }
        }
    }

    #[test]
    fn reuse_lane_validates_before_mask_and_flag_decisions() {
        for lane in [i64::MIN, -1, 0, 3, i64::MAX] {
            assert_eq!(ccc_reuse_lane(lane, 1, 0, 0), -1);
            assert_eq!(ccc_reuse_lane(lane, 3, 1, 1), -1);
        }
        for first_mask in [i64::MIN, -1, 0, 4, i64::MAX] {
            assert_eq!(ccc_reuse_lane(1, first_mask, 0, 0), -1);
            assert_eq!(ccc_reuse_lane(2, first_mask, 1, 1), -1);
        }
        for invalid in [i64::MIN, -1, 2, i64::MAX] {
            for other in 0..=1 {
                for first_mask in 1..=3 {
                    assert_eq!(ccc_reuse_lane(1, first_mask, invalid, other), -1);
                    assert_eq!(ccc_reuse_lane(2, first_mask, other, invalid), -1);
                }
            }
        }
    }

    #[test]
    fn child_count_handles_empty_full_single_and_mixed_masks() {
        for width in 1..=32 {
            let limit = (1_i64 << width) - 1;
            assert_eq!(ccc_child_count(width, 0), 0);
            assert_eq!(ccc_child_count(width, limit), width);
            assert_eq!(ccc_child_count(width, limit & 0xaaaa_aaaa), width / 2);
            for bit in 0..width {
                assert_eq!(ccc_child_count(width, 1_i64 << bit), 1);
            }
        }
        assert_eq!(ccc_child_count(32, 0x8000_0001), 2);
    }

    #[test]
    fn child_count_rejects_width_and_mask_boundaries_before_counting() {
        for width in [i64::MIN, -1, 0, 33, i64::MAX] {
            assert_eq!(ccc_child_count(width, 0), -1);
            assert_eq!(ccc_child_count(width, i64::MAX), -1);
        }
        for width in 1..=32 {
            for mask in [i64::MIN, -1, 1_i64 << width, i64::MAX] {
                assert_eq!(ccc_child_count(width, mask), -1);
            }
        }
    }

    #[test]
    fn child_pending_accepts_nonnegative_leases_and_checks_live_first() {
        for leases in [0, 1, 2, i64::MAX] {
            for live in 0..=1 {
                let expected = i64::from(leases != 0 || live != 0);
                assert_eq!(ccc_child_pending(leases, live), expected);
            }
            for live in [i64::MIN, -1, 2, i64::MAX] {
                assert_eq!(ccc_child_pending(leases, live), -1);
            }
        }
        for leases in [i64::MIN, -1] {
            for live in 0..=1 {
                assert_eq!(ccc_child_pending(leases, live), -1);
            }
        }
    }

    #[test]
    fn handoff_guard_checks_all_combinations_and_validates_every_flag() {
        for front in 0..=1 {
            for valid in 0..=1 {
                for same in 0..=1 {
                    let expected = i64::from(front + valid + same == 3);
                    assert_eq!(ccc_handoff_guard(front, valid, same), expected);
                }
                for invalid in [i64::MIN, -1, 2, i64::MAX] {
                    assert_eq!(ccc_handoff_guard(invalid, front, valid), -1);
                    assert_eq!(ccc_handoff_guard(front, invalid, valid), -1);
                    assert_eq!(ccc_handoff_guard(front, valid, invalid), -1);
                }
            }
        }
    }
}
