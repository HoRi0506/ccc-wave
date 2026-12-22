/// Settle one or two completed lanes into a packed decision.
///
/// `done` is a lane mask with one or two bits set in 1..=255, `failed` is a
/// subset of it (possibly empty) and `prior` is 1 when an error is already held.
/// Any other input returns -1.
///
/// - bits 0..=7: successful 1-based lanes, ascending, one per nibble
/// - bits 8..=15: successful lane mask
/// - bits 16..=19: lowest failed lane to adopt as the first error, or 0
/// - bits 20..=21: action when not cancelled (0 continue, 2 stop and cancel)
/// - bits 22..=23: action when cancelled (1 cancelled, 2 stop and cancel)
#[unsafe(no_mangle)]
pub extern "C" fn ccc_settle(done: i64, failed: i64, prior: i64) -> i64 {
    let valid = (1..=255).contains(&done)
        && done.count_ones() <= 2
        && failed & !done == 0
        && (0..=1).contains(&prior);
    if !valid || failed != 0 || prior != 0 {
        // The run stops here, so any predicted submission is stale.
        crate::planning::queue_transitions::queue_engine::resident::invalidate();
    }
    if !valid {
        return -1;
    }
    let succeeded = done & !failed;
    let first_error = if prior == 0 {
        super::ccc_collect_order(failed) & 0xf
    } else {
        0
    };
    let (action, cancelled_action) = if failed != 0 || prior == 1 {
        (2, 2)
    } else {
        (0, 1)
    };
    super::ccc_collect_order(succeeded)
        | (succeeded << 8)
        | (first_error << 16)
        | (action << 20)
        | (cancelled_action << 22)
}

#[cfg(test)]
mod tests {
    use super::ccc_settle;
    use crate::planning::queue_transitions::dispatch_pair::ccc_dispatch_pair;
    use crate::planning::queue_transitions::queue_engine::resident;

    fn seed_prediction() {
        assert!(ccc_dispatch_pair(3, 0, 0, 0, 0) >= 0);
        assert!(resident::has_cached_state());
    }

    #[test]
    fn failed_prior_and_invalid_settlements_clear_prediction() {
        for (done, failed, prior) in [
            (1, 1, 0),
            (5, 4, 0),
            (1, 0, 1),
            (5, 5, 1),
            (0, 0, 0),
            (7, 0, 0),
            (1, 2, 0),
            (1, 0, 2),
            (1, 0, -1),
            (i64::MIN, 0, 0),
            (i64::MAX, 0, 0),
        ] {
            seed_prediction();
            ccc_settle(done, failed, prior);
            assert!(
                !resident::has_cached_state(),
                "done {done}, failed {failed}, prior {prior}"
            );
        }
    }

    #[test]
    fn successful_settlements_keep_prediction() {
        for done in [1, 3, 5, 128] {
            seed_prediction();
            assert!(ccc_settle(done, 0, 0) >= 0);
            assert!(resident::has_cached_state(), "done {done}");
        }
    }

    /// Lane-by-lane model that does not share the packing helper.
    fn expected(done: i64, failed: i64, prior: i64) -> i64 {
        let mut result = 0_i64;
        let mut shift = 0_u32;
        let mut first = 0_i64;
        for lane in 1..=8_i64 {
            let bit = 1_i64 << (lane - 1);
            if done & bit == 0 {
                continue;
            }
            if failed & bit == 0 {
                result |= (lane << shift) | (bit << 8);
                shift += 4;
            } else if first == 0 {
                first = lane;
            }
        }
        if prior == 0 {
            result |= first << 16;
        }
        let actions = if first != 0 || prior == 1 {
            0b1010
        } else {
            0b0100
        };
        result | (actions << 20)
    }

    #[test]
    fn all_valid_combinations_match_and_non_subsets_are_rejected() {
        let mut valid = 0;
        for low in 0..8 {
            for high in low..8 {
                let done = (1_i64 << low) | (1_i64 << high);
                for failed in 0..=255_i64 {
                    for prior in 0..=1 {
                        let want = if failed & done == failed {
                            valid += 1;
                            expected(done, failed, prior)
                        } else {
                            -1
                        };
                        assert_eq!(
                            ccc_settle(done, failed, prior),
                            want,
                            "done {done}, failed {failed}, prior {prior}"
                        );
                    }
                }
            }
        }
        // 8 single lanes * 2 subsets * 2 priors + 28 pairs * 4 subsets * 2 priors.
        assert_eq!(valid, 256);
    }

    #[test]
    fn every_subset_of_lanes_one_and_three_is_accepted() {
        let cases = [
            (0, 0, 0x0040_0531),
            (1, 0, 0x00A1_0403),
            (4, 0, 0x00A3_0101),
            (5, 0, 0x00A1_0000),
            (0, 1, 0x00A0_0531),
            (1, 1, 0x00A0_0403),
            (4, 1, 0x00A0_0101),
            (5, 1, 0x00A0_0000),
        ];
        for (failed, prior, want) in cases {
            assert_eq!(
                ccc_settle(5, failed, prior),
                want,
                "failed {failed}, prior {prior}"
            );
        }
    }

    #[test]
    fn failed_bits_outside_done_are_rejected() {
        for failed in [i64::MIN, -1, 2, 3, 6, 7, 8, 128, 256, 260, i64::MAX] {
            for prior in 0..=1 {
                assert_eq!(
                    ccc_settle(5, failed, prior),
                    -1,
                    "failed {failed}, prior {prior}"
                );
            }
        }
    }

    #[test]
    fn done_masks_without_one_or_two_lanes_are_rejected() {
        for done in 0..=255_i64 {
            let lanes = (0..8).filter(|bit| done & (1_i64 << bit) != 0).count();
            if !(1..=2).contains(&lanes) {
                assert_eq!(ccc_settle(done, 0, 0), -1, "done {done}");
                assert_eq!(ccc_settle(done, done, 1), -1, "done {done}");
            }
        }
    }

    #[test]
    fn out_of_range_done_and_prior_are_rejected() {
        for done in [i64::MIN, -256, -1, 256, 257, 512, i64::MAX] {
            for prior in 0..=1 {
                assert_eq!(ccc_settle(done, 0, prior), -1, "done {done}");
            }
        }
        for prior in [i64::MIN, -1, 2, 3, i64::MAX] {
            for failed in [0, 1, 4, 5] {
                assert_eq!(ccc_settle(5, failed, prior), -1, "prior {prior}");
            }
        }
    }
}
