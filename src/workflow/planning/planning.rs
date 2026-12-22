#[path = "code_graph/eviction.rs"]
mod eviction;
#[path = "code_graph/impact.rs"]
mod impact;
#[path = "lane_policy.rs"]
mod lane_policy;
#[path = "code_graph/lex.rs"]
mod lex;
#[path = "code_graph/python_plain.rs"]
mod python_plain;
#[path = "queue_slot.rs"]
mod queue_slot;
#[path = "queue_transitions.rs"]
pub(crate) mod queue_transitions;
#[path = "code_graph/rows.rs"]
mod rows;
#[path = "stage_plan.rs"]
mod stage_plan;

#[unsafe(no_mangle)]
pub extern "C" fn ccc_rank(size: i64, pref: i64) -> i64 {
    if !(0..=1).contains(&size) || !(0..=2).contains(&pref) {
        return -1;
    }
    match pref {
        0 if size == 0 => 2,
        0 => 1,
        _ => pref,
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_worker(first: i64, second: i64, allow: i64) -> i64 {
    if !(1..=3).contains(&first) || !(1..=3).contains(&second) || !(0..=1).contains(&allow) {
        return -1;
    }
    if first <= 2 {
        1
    } else if allow == 1 && second == 1 {
        2
    } else {
        0
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_model(a: i64, b: i64, pref: i64) -> i64 {
    if !(0..=3).contains(&a) || !(0..=3).contains(&b) || !(0..=2).contains(&pref) {
        return -1;
    }
    if pref != 2 && a == 3 {
        1
    } else if pref != 1 && b == 3 {
        2
    } else {
        0
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_effort(provider: i64, review: i64) -> i64 {
    match (provider, review) {
        (1, 0) | (2, 1) => 2,
        (1, 1) => 3,
        (2, 0) => 1,
        _ => -1,
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_ready(n: i64, lo: i64, hi: i64, done: i64, busy: i64) -> i64 {
    if !(1..=8).contains(&n) {
        return -1;
    }
    let (Ok(lo), Ok(hi)) = (u32::try_from(lo), u32::try_from(hi)) else {
        return -1;
    };
    let lanes = (1_u32 << n as u32) - 1;
    if !(0..=i64::from(lanes)).contains(&done) || !(0..=i64::from(lanes)).contains(&busy) {
        return -1;
    }
    let done = done as u32;
    let busy = busy as u32;
    let mut ready = 0_u32;
    for lane in 0..8_u32 {
        let word = if lane < 4 { lo } else { hi };
        let dependencies = (word >> ((lane % 4) * 8)) & 0xff;
        if dependencies & !lanes != 0 || (lane >= n as u32 && dependencies != 0) {
            return -1;
        }
        let bit = 1_u32 << lane;
        if lane < n as u32 && (done | busy) & bit == 0 && dependencies & !done == 0 {
            ready |= bit;
        }
    }
    i64::from(ready)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ranks_cover_sizes_and_preferences() {
        for (size, expected) in [(0, 2), (1, 1)] {
            assert_eq!(ccc_rank(size, 0), expected);
            assert_eq!(ccc_rank(size, 1), 1);
            assert_eq!(ccc_rank(size, 2), 2);
        }
        for invalid in [i64::MIN, -1, 2, i64::MAX] {
            assert_eq!(ccc_rank(invalid, 1), -1);
        }
        for invalid in [i64::MIN, -1, 3, i64::MAX] {
            assert_eq!(ccc_rank(0, invalid), -1);
        }
    }

    #[test]
    fn workers_cover_all_valid_combinations() {
        let expected = [
            [[1, 1], [1, 1], [1, 1]],
            [[1, 1], [1, 1], [1, 1]],
            [[0, 2], [0, 0], [0, 0]],
        ];
        for first in 1..=3 {
            for second in 1..=3 {
                for allow in 0..=1 {
                    assert_eq!(
                        ccc_worker(first, second, allow),
                        expected[(first - 1) as usize][(second - 1) as usize][allow as usize]
                    );
                }
            }
        }
        for invalid in [i64::MIN, -1, 0, 4, i64::MAX] {
            assert_eq!(ccc_worker(invalid, 1, 1), -1);
            assert_eq!(ccc_worker(1, invalid, 1), -1);
        }
        for invalid in [i64::MIN, -1, 2, i64::MAX] {
            assert_eq!(ccc_worker(1, 1, invalid), -1);
        }
    }

    #[test]
    fn models_require_both_efforts_and_respect_preferences() {
        for a in 0..=3 {
            for b in 0..=3 {
                let expected = match (a, b) {
                    (3, _) => 1,
                    (_, 3) => 2,
                    _ => 0,
                };
                assert_eq!(ccc_model(a, b, 0), expected);
                assert_eq!(ccc_model(a, b, 1), if a == 3 { 1 } else { 0 });
                assert_eq!(ccc_model(a, b, 2), if b == 3 { 2 } else { 0 });
            }
        }
        for invalid in [i64::MIN, -1, 4, i64::MAX] {
            assert_eq!(ccc_model(invalid, 3, 2), -1);
            assert_eq!(ccc_model(3, invalid, 1), -1);
        }
        for invalid in [i64::MIN, -1, 3, i64::MAX] {
            assert_eq!(ccc_model(3, 3, invalid), -1);
        }
    }

    #[test]
    fn efforts_cover_valid_and_invalid_inputs() {
        assert_eq!(ccc_effort(1, 0), 2);
        assert_eq!(ccc_effort(1, 1), 3);
        assert_eq!(ccc_effort(2, 0), 1);
        assert_eq!(ccc_effort(2, 1), 2);
        for invalid in [i64::MIN, -1, 0, 3, i64::MAX] {
            assert_eq!(ccc_effort(invalid, 0), -1);
        }
        for invalid in [i64::MIN, -1, 2, i64::MAX] {
            assert_eq!(ccc_effort(1, invalid), -1);
        }
    }

    #[test]
    fn readiness_handles_dependencies_completion_and_overlap() {
        assert_eq!(ccc_ready(1, 0, 0, 0, 0), 1);
        assert_eq!(ccc_ready(1, 0, 0, 1, 1), 0);
        assert_eq!(ccc_ready(2, 2, 0, 0, 0), 2);
        assert_eq!(ccc_ready(2, 2, 0, 2, 2), 1);
        assert_eq!(ccc_ready(2, 0, 0, 0, 1), 2);
        assert_eq!(ccc_ready(3, 0x030000, 0, 1, 0), 2);
        assert_eq!(ccc_ready(3, 0x030000, 0, 3, 0), 4);
    }

    #[test]
    fn readiness_handles_lane_eight_and_word_boundaries() {
        assert_eq!(ccc_ready(8, 0, 0, 0, 0), 255);
        assert_eq!(ccc_ready(8, 0, 1 << 24, 1, 0x7e), 128);
        assert_eq!(ccc_ready(8, 0, 1 << 24, 0, 0x7f), 0);
        assert_eq!(ccc_ready(8, 0, 0, 255, 255), 0);
        let word = i64::from(u32::MAX);
        assert_eq!(ccc_ready(8, word, word, 0, 0), 0);
        assert_eq!(ccc_ready(8, word, word, 255, 0), 0);
        for lane in 0..8 {
            let row = 1_i64 << ((lane % 4) * 8);
            let (lo, hi) = if lane < 4 { (row, 0) } else { (0, row) };
            assert_eq!(ccc_ready(8, lo, hi, 0, 0), 255 & !(1 << lane));
            assert_eq!(ccc_ready(8, lo, hi, 1, 0), 254);
        }
    }

    #[test]
    fn readiness_cycles_and_self_dependencies_do_not_progress() {
        assert_eq!(ccc_ready(1, 1, 0, 0, 0), 0);
        assert_eq!(ccc_ready(2, 0x0102, 0, 0, 0), 0);
        assert_eq!(ccc_ready(3, 0x0102, 0, 0, 0), 4);
        assert_eq!(ccc_ready(8, 0, 0x80000000, 0, 0), 127);
    }

    #[test]
    fn readiness_rejects_invalid_sizes_words_and_masks() {
        for n in [i64::MIN, -1, 0, 9, i64::MAX] {
            assert_eq!(ccc_ready(n, 0, 0, 0, 0), -1);
        }
        for word in [i64::MIN, -1, i64::from(u32::MAX) + 1, i64::MAX] {
            assert_eq!(ccc_ready(8, word, 0, 0, 0), -1);
            assert_eq!(ccc_ready(8, 0, word, 0, 0), -1);
        }
        for n in 1..=8 {
            for invalid in [i64::MIN, -1, 1 << n, i64::MAX] {
                assert_eq!(ccc_ready(n, 0, 0, invalid, 0), -1);
                assert_eq!(ccc_ready(n, 0, 0, 0, invalid), -1);
            }
            for lane in 0..8 {
                let dependency = if n < 8 { 1_i64 << n } else { 0 };
                let row = if lane >= n { 1 } else { dependency };
                if row == 0 {
                    continue;
                }
                let word = row << ((lane % 4) * 8);
                let (lo, hi) = if lane < 4 { (word, 0) } else { (0, word) };
                assert_eq!(ccc_ready(n, lo, hi, 0, 0), -1);
            }
        }
    }
}
