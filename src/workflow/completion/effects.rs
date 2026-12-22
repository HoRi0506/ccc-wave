/// Settle completed lanes and append a per-lane effect for each lane.
///
/// Validation is delegated to `ccc_settle`; any input it rejects returns -1.
/// For valid input, bits 0..=23 are the unchanged settled decision (including
/// both cancellation action fields). Each lane then gets two bits at shift
/// `24 + 2 * (lane - 1)`:
///
/// - 0: lane not completed
/// - 1: store success
/// - 2: adopt as the first new error
/// - 3: discard this failure
#[unsafe(no_mangle)]
pub extern "C" fn ccc_settle_effects(done: i64, failed: i64, prior: i64) -> i64 {
    let settled = super::settle::ccc_settle(done, failed, prior);
    if settled < 0 {
        return -1;
    }
    let first_error = (settled >> 16) & 0xf;
    // Spread completed and failed masks as two independent eight-bit planes.
    // Completed lanes supply the low bit; failures also supply the high bit.
    let mut planes = done | (failed << 16);
    planes = (planes | (planes << 4)) & 0x0f0f_0f0f;
    planes = (planes | (planes << 2)) & 0x3333_3333;
    planes = (planes | (planes << 1)) & 0x5555_5555;
    let mut effects = (planes & 0xffff) | ((planes >> 16) << 1);
    if first_error != 0 {
        // Adoption is 2 rather than discard's 3.
        effects &= !(1_i64 << (2 * (first_error - 1)));
    }
    settled | (effects << 24)
}

#[cfg(test)]
mod tests {
    use super::super::settle::ccc_settle;
    use super::ccc_settle_effects;
    use crate::planning::queue_transitions::dispatch_pair::ccc_dispatch_pair;
    use crate::planning::queue_transitions::queue_engine::resident;

    #[test]
    fn only_successful_settlements_keep_prediction() {
        for (done, failed, prior, keeps) in [
            (1, 0, 0, true),
            (5, 0, 0, true),
            (5, 4, 0, false),
            (5, 0, 1, false),
            (0, 0, 0, false),
            (1, 2, 0, false),
            (1, 0, 2, false),
        ] {
            assert!(ccc_dispatch_pair(3, 0, 0, 0, 0) >= 0);
            assert!(resident::has_cached_state());
            ccc_settle_effects(done, failed, prior);
            assert_eq!(
                resident::has_cached_state(),
                keeps,
                "done {done}, failed {failed}, prior {prior}"
            );
        }
    }

    /// Lane-by-lane effect model that does not read the settled decision.
    fn expected_effects(done: i64, failed: i64, prior: i64) -> i64 {
        let mut effects = 0_i64;
        let mut adopted = prior == 1;
        for lane in 1..=8_i64 {
            let bit = 1_i64 << (lane - 1);
            if done & bit == 0 {
                continue;
            }
            let effect = if failed & bit == 0 {
                1
            } else if !adopted {
                adopted = true;
                2
            } else {
                3
            };
            effects |= effect << (24 + 2 * (lane - 1));
        }
        effects
    }

    #[test]
    fn all_small_inputs_match_model_and_settle_validation() {
        let mut valid = 0;
        for done in 0..=255_i64 {
            for failed in 0..=255_i64 {
                for prior in -1..=2_i64 {
                    let settled = ccc_settle(done, failed, prior);
                    let got = ccc_settle_effects(done, failed, prior);
                    if settled == -1 {
                        assert_eq!(got, -1, "done {done}, failed {failed}, prior {prior}");
                        continue;
                    }
                    valid += 1;
                    assert_eq!(got & 0xff_ffff, settled, "low bits done {done}");
                    assert_eq!(
                        got & !0xff_ffff,
                        expected_effects(done, failed, prior),
                        "done {done}, failed {failed}, prior {prior}"
                    );
                    assert_eq!(got >> 40, 0, "unexpected high bits done {done}");
                }
            }
        }
        assert_eq!(valid, 256);
    }

    #[test]
    fn lanes_one_and_three_examples() {
        let cases = [
            (0, 0, 0x1140_0531),
            (1, 0, 0x12A1_0403),
            (4, 0, 0x21A3_0101),
            (5, 0, 0x32A1_0000),
            (0, 1, 0x11A0_0531),
            (1, 1, 0x13A0_0403),
            (4, 1, 0x31A0_0101),
            (5, 1, 0x33A0_0000),
        ];
        for (failed, prior, want) in cases {
            assert_eq!(
                ccc_settle_effects(5, failed, prior),
                want,
                "failed {failed}, prior {prior}"
            );
        }
    }

    #[test]
    fn highest_lane_uses_top_effect_field() {
        assert_eq!(ccc_settle_effects(128, 0, 0) >> 38, 1);
        assert_eq!(ccc_settle_effects(128, 128, 0) >> 38, 2);
        assert_eq!(ccc_settle_effects(128, 128, 1) >> 38, 3);
    }

    #[test]
    fn out_of_range_boundaries_are_rejected() {
        let extremes = [i64::MIN, -256, -1, 256, 257, 512, i64::MAX];
        for value in extremes {
            for prior in 0..=1 {
                assert_eq!(ccc_settle_effects(value, 0, prior), -1, "done {value}");
                assert_eq!(ccc_settle_effects(5, value, prior), -1, "failed {value}");
            }
            assert_eq!(ccc_settle_effects(5, 0, value), -1, "prior {value}");
        }
        for prior in [i64::MIN, -1, 2, 3, i64::MAX] {
            assert_eq!(ccc_settle_effects(1, 1, prior), -1, "prior {prior}");
        }
        assert_eq!(ccc_settle_effects(0, 0, 0), -1);
        assert_eq!(ccc_settle_effects(7, 0, 0), -1);
        assert_eq!(ccc_settle_effects(255, 255, 1), -1);
    }
}
