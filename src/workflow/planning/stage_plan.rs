/// Packs each lane's 1-based topological stage into 4 bits, lane 1 lowest.
/// Returns -1 for input rejected by `ccc_ready` and -2 for a dependency cycle.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_stage_plan(n: i64, lo: i64, hi: i64) -> i64 {
    if !(1..=8).contains(&n) {
        return -1;
    }
    let lanes = (1_i64 << n) - 1;
    let mut done = 0_i64;
    let mut stage = 0_i64;
    let mut plan = 0_i64;
    // Every pass completes at least one lane or returns, so at most n passes run.
    while done != lanes {
        let ready = super::ccc_ready(n, lo, hi, done, 0);
        if ready < 0 {
            return -1;
        }
        if ready == 0 {
            return -2;
        }
        stage += 1;
        for lane in 0..n {
            if (ready >> lane) & 1 == 1 {
                plan |= stage << (lane * 4);
            }
        }
        done |= ready;
    }
    plan
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn independent_lanes_share_the_first_stage() {
        let mut expected = 0;
        for n in 1..=8 {
            expected = (expected << 4) | 1;
            assert_eq!(ccc_stage_plan(n, 0, 0), expected);
        }
    }

    #[test]
    fn eight_lane_chains_use_every_stage_in_both_directions() {
        assert_eq!(ccc_stage_plan(8, 0x04020100, 0x40201008), 0x87654321);
        assert_eq!(ccc_stage_plan(8, 0x10080402, 0x00804020), 0x12345678);
    }

    #[test]
    fn branches_merge_after_their_latest_dependency() {
        assert_eq!(ccc_stage_plan(4, 0x06010100, 0), 0x3221);
        assert_eq!(ccc_stage_plan(5, 0x06010100, 0x08), 0x43221);
        assert_eq!(ccc_stage_plan(3, 0x030100, 0), 0x321);
    }

    #[test]
    fn cycles_are_reported_even_after_partial_progress() {
        assert_eq!(ccc_stage_plan(1, 1, 0), -2);
        assert_eq!(ccc_stage_plan(2, 0x0102, 0), -2);
        assert_eq!(ccc_stage_plan(3, 0x0102, 0), -2);
        assert_eq!(ccc_stage_plan(3, 0x020500, 0), -2);
        assert_eq!(ccc_stage_plan(8, 0, 0x80000000), -2);
        let word = i64::from(u32::MAX);
        assert_eq!(ccc_stage_plan(8, word, word), -2);
    }

    #[test]
    fn invalid_sizes_and_words_are_rejected() {
        for n in [i64::MIN, -1, 0, 9, i64::MAX] {
            assert_eq!(ccc_stage_plan(n, 0, 0), -1);
        }
        for word in [i64::MIN, -1, i64::from(u32::MAX) + 1, i64::MAX] {
            assert_eq!(ccc_stage_plan(8, word, 0), -1);
            assert_eq!(ccc_stage_plan(8, 0, word), -1);
        }
    }

    #[test]
    fn invalid_padding_is_rejected_before_cycles() {
        assert_eq!(ccc_stage_plan(1, 0x0100, 0), -1);
        assert_eq!(ccc_stage_plan(4, 0, 1), -1);
        assert_eq!(ccc_stage_plan(7, 0, 1 << 24), -1);
        assert_eq!(ccc_stage_plan(2, 0x04, 0), -1);
        assert_eq!(ccc_stage_plan(2, 0x010102, 0), -1);
    }
}
