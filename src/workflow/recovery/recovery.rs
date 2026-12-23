#[path = "cleanup_selection.rs"]
mod cleanup_selection;
#[path = "queue_ownership.rs"]
mod queue_ownership;
#[path = "queue_recovery.rs"]
mod queue_recovery;
#[path = "receipt_shape.rs"]
mod receipt_shape;
#[path = "recovery_decisions.rs"]
mod recovery_decisions;
#[path = "resume_checks.rs"]
mod resume_checks;
#[path = "resume_evidence.rs"]
mod resume_evidence;
#[path = "resume_order.rs"]
mod resume_order;
#[path = "retry_lanes.rs"]
mod retry_lanes;
#[path = "retry_plan.rs"]
mod retry_plan;

fn valid_flags(flags: &[i64]) -> bool {
    flags.iter().all(|&flag| flag == 0 || flag == 1)
}

fn valid_mask(mask: i64, limit: i64) -> bool {
    mask >= 0 && mask & !limit == 0
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_turn(a: i64, b: i64, c: i64, d: i64) -> i64 {
    let events = [a, b, c, d];
    if events.iter().any(|event| !(0..=6).contains(event)) {
        return -1;
    }
    match events {
        [1, 2, 0, 0] => 1,
        [1, 3, 4, 5] | [6, 4, 5, 0] => 2,
        _ => 0,
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_reuse(n: i64, ok: i64, bad: i64, preds: i64) -> i64 {
    if !(3..=8).contains(&n) {
        return -1;
    }
    let limit = (1_i64 << n) - 1;
    if [ok, bad, preds]
        .iter()
        .any(|&mask| !valid_mask(mask, limit))
    {
        return -1;
    }
    if ok != 0 && bad != 0 && ok & bad == 0 && preds & !ok == 0 {
        ok
    } else {
        0
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_retryable(go: i64, revision: i64, carried: i64, total: i64) -> i64 {
    if !valid_flags(&[go]) {
        return -1;
    }
    i64::from(go == 1 && revision == 1 && carried >= 1 && carried < total && total <= 8)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_remove(recoverable: i64, watched: i64) -> i64 {
    if !valid_flags(&[recoverable, watched]) {
        return -1;
    }
    i64::from(recoverable == 1 && watched == 0)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_interrupt(n: i64, mask: i64) -> i64 {
    if !(0..=8).contains(&n) {
        return -1;
    }
    let limit = (1_i64 << n) - 1;
    if !valid_mask(mask, limit) {
        return -1;
    }
    if mask.count_ones() == 1 {
        i64::from(mask.trailing_zeros()) + 1
    } else {
        0
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_apply(code: i64, workbench: i64, extension: i64) -> i64 {
    if !valid_flags(&[code, workbench, extension]) {
        return -1;
    }
    i64::from(code == 1 && workbench == 0 && extension == 0)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_rollback(created: i64, matches: i64) -> i64 {
    if !valid_flags(&[created, matches]) {
        return -1;
    }
    if created == 0 {
        1
    } else if matches == 1 {
        2
    } else {
        0
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn turn_accepts_only_complete_right_padded_sequences() {
        for a in 0..=6 {
            for b in 0..=6 {
                for c in 0..=6 {
                    for d in 0..=6 {
                        let expected = match [a, b, c, d] {
                            [1, 2, 0, 0] => 1,
                            [1, 3, 4, 5] | [6, 4, 5, 0] => 2,
                            _ => 0,
                        };
                        assert_eq!(ccc_turn(a, b, c, d), expected);
                    }
                }
            }
        }
        for invalid in [i64::MIN, -1, 7, i64::MAX] {
            assert_eq!(ccc_turn(invalid, 0, 0, 0), -1);
            assert_eq!(ccc_turn(0, invalid, 0, 0), -1);
            assert_eq!(ccc_turn(0, 0, invalid, 0), -1);
            assert_eq!(ccc_turn(0, 0, 0, invalid), -1);
        }
    }

    #[test]
    fn reuse_checks_masks_before_deciding_and_supports_lane_eight() {
        for (n, ok, bad, preds, expected) in [
            (3, 1, 2, 0, 1),
            (3, 3, 4, 3, 3),
            (8, 128, 1, 128, 128),
            (8, 127, 128, 127, 127),
            (3, 0, 2, 0, 0),
            (3, 1, 0, 0, 0),
            (3, 3, 2, 0, 0),
            (3, 1, 2, 2, 0),
            (3, 1, 2, 4, 0),
            (8, 255, 0, 255, 0),
            (2, 0, 0, 0, -1),
            (9, 0, 0, 0, -1),
            (i64::MIN, 0, 0, 0, -1),
            (i64::MAX, 0, 0, 0, -1),
            (3, -1, 0, 0, -1),
            (3, 0, -1, 0, -1),
            (3, 0, 0, -1, -1),
            (3, 8, 0, 0, -1),
            (3, 0, 8, 0, -1),
            (8, 0, 0, 256, -1),
        ] {
            assert_eq!(ccc_reuse(n, ok, bad, preds), expected);
        }
    }

    #[test]
    fn retryable_accepts_signed_counts_and_checks_strict_bounds() {
        for (go, revision, carried, total, expected) in [
            (1, 1, 1, 2, 1),
            (1, 1, 7, 8, 1),
            (0, 1, 1, 2, 0),
            (1, 0, 1, 2, 0),
            (1, 2, 1, 2, 0),
            (1, i64::MIN, 1, 2, 0),
            (1, i64::MAX, 1, 2, 0),
            (1, 1, 0, 2, 0),
            (1, 1, 1, 1, 0),
            (1, 1, 8, 8, 0),
            (1, 1, 1, 9, 0),
            (1, 1, i64::MIN, i64::MAX, 0),
            (1, 1, i64::MAX, i64::MIN, 0),
            (0, 1, i64::MIN, i64::MAX, 0),
            (-1, 0, 0, 0, -1),
            (2, 0, 0, 0, -1),
        ] {
            assert_eq!(ccc_retryable(go, revision, carried, total), expected);
        }
    }

    #[test]
    fn remove_validates_both_flags_before_deciding() {
        for recoverable in 0..=1 {
            for watched in 0..=1 {
                let expected = i64::from(recoverable == 1 && watched == 0);
                assert_eq!(ccc_remove(recoverable, watched), expected);
            }
        }
        assert_eq!(ccc_remove(0, 2), -1);
        assert_eq!(ccc_remove(-1, 1), -1);
    }

    #[test]
    fn interrupt_handles_empty_lanes_and_every_single_lane() {
        assert_eq!(ccc_interrupt(0, 0), 0);
        for n in 1..=8 {
            assert_eq!(ccc_interrupt(n, 0), 0);
            for lane in 0..n {
                assert_eq!(ccc_interrupt(n, 1_i64 << lane), lane + 1);
            }
        }
        assert_eq!(ccc_interrupt(8, 129), 0);
        assert_eq!(ccc_interrupt(8, 255), 0);
        for (n, mask) in [(0, 1), (8, 256), (8, -1), (-1, 0), (9, 0)] {
            assert_eq!(ccc_interrupt(n, mask), -1);
        }
        assert_eq!(ccc_interrupt(i64::MAX, 0), -1);
    }

    #[test]
    fn apply_checks_all_flags_before_deciding() {
        for code in 0..=1 {
            for workbench in 0..=1 {
                for extension in 0..=1 {
                    let expected = i64::from(code == 1 && workbench == 0 && extension == 0);
                    assert_eq!(ccc_apply(code, workbench, extension), expected);
                }
            }
        }
        assert_eq!(ccc_apply(-1, 1, 1), -1);
        assert_eq!(ccc_apply(0, 2, 0), -1);
        assert_eq!(ccc_apply(0, 0, -1), -1);
    }

    #[test]
    fn rollback_restores_existing_and_guards_new_file_removal() {
        assert_eq!(ccc_rollback(0, 0), 1);
        assert_eq!(ccc_rollback(0, 1), 1);
        assert_eq!(ccc_rollback(1, 0), 0);
        assert_eq!(ccc_rollback(1, 1), 2);
        assert_eq!(ccc_rollback(0, 2), -1);
        assert_eq!(ccc_rollback(-1, 0), -1);
        assert_eq!(ccc_rollback(2, 1), -1);
    }
}
