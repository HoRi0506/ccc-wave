#[cfg(unix)]
#[path = "child_lease.rs"]
mod child_lease;
#[cfg(all(test, unix))]
#[path = "child_lease_tests.rs"]
mod child_lease_tests;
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
#[path = "recovery_tests.rs"]
mod tests;
