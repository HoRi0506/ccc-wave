#[path = "dispatch_pair.rs"]
pub(crate) mod dispatch_pair;
#[path = "../scheduling/queue_engine.rs"]
pub(crate) mod queue_engine;

#[unsafe(no_mangle)]
pub extern "C" fn ccc_ticket_position(
    resume: i64,
    status: i64,
    attempts: i64,
    count: i64,
    mask: i64,
) -> i64 {
    if !(0..=1).contains(&resume) || !(0..=8).contains(&count) {
        return -1;
    }
    if mask < 0 || mask >= (1_i64 << count as u32) || mask.count_ones() > 1 {
        return -1;
    }
    if mask == 0 || (resume == 1 && (status != -9 || attempts != 0)) {
        return 0;
    }
    i64::from(mask.trailing_zeros()) + 1
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_ready_pick(n: i64, lo: i64, hi: i64, done: i64, busy: i64) -> i64 {
    let mask = super::ccc_ready(n, lo, hi, done, busy);
    if mask < 0 {
        return -1;
    }
    if mask == 0 {
        return 0;
    }
    (mask << 4) | (i64::from(mask.trailing_zeros()) + 1)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_runner_status(present: i64, held: i64, same: i64) -> i64 {
    if !(0..=1).contains(&present) || !(0..=1).contains(&held) || !(0..=1).contains(&same) {
        return -1;
    }
    if present == 0 {
        0
    } else if held == 1 {
        1
    } else if same == 1 {
        2
    } else {
        0
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ticket_positions_cover_empty_masks_lanes_and_resume_priority() {
        for count in 0..=8 {
            for resume in 0..=1 {
                for status in [i64::MIN, -9, -1, 0, i64::MAX] {
                    for attempts in [i64::MIN, -1, 0, 1, i64::MAX] {
                        assert_eq!(ccc_ticket_position(resume, status, attempts, count, 0), 0);
                        for lane in 0..count {
                            let expected = if resume == 0 || (status == -9 && attempts == 0) {
                                lane + 1
                            } else {
                                0
                            };
                            assert_eq!(
                                ccc_ticket_position(resume, status, attempts, count, 1 << lane),
                                expected
                            );
                        }
                    }
                }
            }
        }
    }

    #[test]
    fn ticket_positions_validate_before_ignoring_state_or_empty_masks() {
        for invalid in [i64::MIN, -1, 2, i64::MAX] {
            assert_eq!(ccc_ticket_position(invalid, -9, 0, 1, 0), -1);
        }
        for invalid in [i64::MIN, -1, 9, i64::MAX] {
            assert_eq!(ccc_ticket_position(0, 0, 0, invalid, 0), -1);
            assert_eq!(ccc_ticket_position(1, 0, 1, invalid, 0), -1);
        }
        for count in 0..=8 {
            let limit = 1_i64 << count;
            for mask in [i64::MIN, -1, limit, i64::MAX] {
                assert_eq!(ccc_ticket_position(0, -9, 0, count, mask), -1);
                assert_eq!(ccc_ticket_position(1, 0, 1, count, mask), -1);
            }
            for mask in 0..limit {
                if mask.count_ones() > 1 {
                    assert_eq!(ccc_ticket_position(0, -9, 0, count, mask), -1);
                    assert_eq!(ccc_ticket_position(1, -9, 0, count, mask), -1);
                    assert_eq!(ccc_ticket_position(1, 0, 1, count, mask), -1);
                }
            }
        }
    }

    #[test]
    fn ready_pick_encodes_every_mask_and_selects_the_lowest_lane() {
        for n in 1..=8 {
            let lanes = (1_i64 << n) - 1;
            for mask in 0..=lanes {
                let picked = ccc_ready_pick(n, 0, 0, 0, lanes ^ mask);
                if mask == 0 {
                    assert_eq!(picked, 0);
                    continue;
                }
                assert_eq!(picked >> 4, mask);
                let lane = (picked & 15) - 1;
                assert!((0..n).contains(&lane));
                assert_ne!(mask & (1_i64 << lane as u32), 0);
                assert_eq!(mask & ((1_i64 << lane as u32) - 1), 0);
            }
        }
        assert_eq!(ccc_ready_pick(1, 0, 0, 0, 0), 17);
        assert_eq!(ccc_ready_pick(8, 0, 0, 0, 0), 4081);
        assert_eq!(ccc_ready_pick(8, 0, 0, 0, 127), 2056);
    }

    #[test]
    fn ready_pick_preserves_dependencies_completion_overlap_and_cycles() {
        assert_eq!(ccc_ready_pick(1, 0, 0, 1, 1), 0);
        assert_eq!(ccc_ready_pick(2, 2, 0, 0, 0), 34);
        assert_eq!(ccc_ready_pick(2, 2, 0, 2, 2), 17);
        assert_eq!(ccc_ready_pick(3, 0x030000, 0, 1, 0), 34);
        assert_eq!(ccc_ready_pick(3, 0x030000, 0, 3, 0), 67);
        assert_eq!(ccc_ready_pick(8, 0, 1 << 24, 1, 0x7e), 2056);
        assert_eq!(ccc_ready_pick(8, 0, 1 << 24, 0, 0x7f), 0);
        assert_eq!(ccc_ready_pick(8, 0, 0, 255, 255), 0);
        assert_eq!(ccc_ready_pick(1, 1, 0, 0, 0), 0);
        assert_eq!(ccc_ready_pick(2, 0x0102, 0, 0, 0), 0);
        assert_eq!(ccc_ready_pick(3, 0x0102, 0, 0, 0), 67);
    }

    #[test]
    fn ready_pick_propagates_invalid_sizes_words_masks_and_dependencies() {
        for n in [i64::MIN, -1, 0, 9, i64::MAX] {
            assert_eq!(ccc_ready_pick(n, 0, 0, 0, 0), -1);
        }
        for word in [i64::MIN, -1, i64::from(u32::MAX) + 1, i64::MAX] {
            assert_eq!(ccc_ready_pick(8, word, 0, 0, 0), -1);
            assert_eq!(ccc_ready_pick(8, 0, word, 0, 0), -1);
        }
        for n in 1..=8 {
            for invalid in [i64::MIN, -1, 1 << n, i64::MAX] {
                assert_eq!(ccc_ready_pick(n, 0, 0, invalid, 0), -1);
                assert_eq!(ccc_ready_pick(n, 0, 0, 0, invalid), -1);
            }
        }
        assert_eq!(ccc_ready_pick(1, 2, 0, 0, 0), -1);
        assert_eq!(ccc_ready_pick(1, 0x0100, 0, 0, 0), -1);
        assert_eq!(ccc_ready_pick(4, 0, 1, 0, 0), -1);
    }

    #[test]
    fn runner_status_covers_all_combinations_and_priorities() {
        let expected = [[[0, 0], [0, 0]], [[0, 2], [1, 1]]];
        for present in 0..=1 {
            for held in 0..=1 {
                for same in 0..=1 {
                    assert_eq!(
                        ccc_runner_status(present, held, same),
                        expected[present as usize][held as usize][same as usize]
                    );
                }
            }
        }
    }

    #[test]
    fn runner_status_validates_all_flags_before_applying_priorities() {
        for invalid in [i64::MIN, -1, 2, i64::MAX] {
            for flag in 0..=1 {
                assert_eq!(ccc_runner_status(invalid, flag, flag), -1);
                assert_eq!(ccc_runner_status(flag, invalid, flag), -1);
                assert_eq!(ccc_runner_status(flag, flag, invalid), -1);
            }
        }
    }
}
