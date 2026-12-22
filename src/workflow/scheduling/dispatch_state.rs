use crate::planning::queue_transitions::queue_engine::resident;

#[path = "dispatch_rules.rs"]
mod dispatch_rules;

const INVALID: i64 = -1;

/// Submit gate: OPEN; blocked checkpoint: CONTINUE.
const PROCEED: i64 = 0;
const BLOCKED: i64 = 1;
const COLLECT: i64 = 2;
const STOP: i64 = 3;
const RETRY: i64 = 4;

const CANCEL: i64 = 1;

const FAILED: i64 = 2;
const MEMORY_DENIED: i64 = 4;
const SLOT_DENIED: i64 = 8;

const DONE: i64 = 2;

/// Decide the next dispatch step, or return -1 for any out-of-range argument.
///
/// Phase 0 is the submit gate, with flags cancel=1, failed=2, memory denied=4
/// and slot denied=8. It returns OPEN 0, BLOCKED 1, COLLECT 2, STOP 3 or RETRY 4.
/// Phase 1 is the blocked checkpoint, with flags cancel=1 and done=2. It returns
/// CONTINUE 0, COLLECT 2 or STOP 3.
/// `retry` must be 0 or 1 in both phases and only affects a denied slot.
/// A cancel flag in either phase, or a failed flag at the submit gate, also
/// clears the resident scheduler prediction.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_dispatch_state(phase: i64, flags: i64, retry: i64) -> i64 {
    match (phase, flags, retry) {
        (0, 0..=15, 0..=1) => {
            if flags & (CANCEL | FAILED) != 0 {
                resident::invalidate();
            }
            submit_gate(flags, retry)
        }
        (1, 0..=3, 0..=1) => {
            // Completion outranks cancellation in the result, not for staleness.
            if flags & CANCEL != 0 {
                resident::invalidate();
            }
            blocked_checkpoint(flags)
        }
        _ => INVALID,
    }
}

const fn submit_gate(flags: i64, retry: i64) -> i64 {
    if flags & CANCEL != 0 {
        STOP
    } else if flags & FAILED != 0 {
        COLLECT
    } else if flags & MEMORY_DENIED != 0 {
        BLOCKED
    } else if flags & SLOT_DENIED != 0 {
        if retry == 1 { RETRY } else { BLOCKED }
    } else {
        PROCEED
    }
}

const fn blocked_checkpoint(flags: i64) -> i64 {
    if flags & DONE != 0 {
        COLLECT
    } else if flags & CANCEL != 0 {
        STOP
    } else {
        PROCEED
    }
}

#[cfg(test)]
mod tests {
    use super::{ccc_dispatch_state, resident};
    use crate::planning::queue_transitions::dispatch_pair::ccc_dispatch_pair;

    // Literal expectations indexed by flags, independent of the implementation.
    const SUBMIT_NO_RETRY: [i64; 16] = [0, 3, 2, 3, 1, 3, 2, 3, 1, 3, 2, 3, 1, 3, 2, 3];
    const SUBMIT_RETRY: [i64; 16] = [0, 3, 2, 3, 1, 3, 2, 3, 4, 3, 2, 3, 1, 3, 2, 3];
    const CHECKPOINT: [i64; 4] = [0, 3, 2, 2];

    #[test]
    fn only_cancel_and_failure_flags_clear_prediction() {
        // Clearing bits: cancel or failed at submit, cancel at the checkpoint.
        for (phase, max_flags, clearing) in [(0, 15, 3), (1, 3, 1)] {
            for flags in 0..=max_flags {
                for retry in 0..=1 {
                    assert!(ccc_dispatch_pair(3, 0, 0, 0, 0) >= 0);
                    assert!(resident::has_cached_state());
                    ccc_dispatch_state(phase, flags, retry);
                    assert_eq!(
                        resident::has_cached_state(),
                        flags & clearing == 0,
                        "phase {phase}, flags {flags}, retry {retry}"
                    );
                }
            }
        }
    }

    #[test]
    fn submit_gate_matches_every_mask_and_retry() {
        for (retry, table) in [(0, SUBMIT_NO_RETRY), (1, SUBMIT_RETRY)] {
            for (flags, expected) in (0_i64..).zip(table) {
                let actual = ccc_dispatch_state(0, flags, retry);
                assert_eq!(actual, expected, "flags {flags}, retry {retry}");
            }
        }
    }

    #[test]
    fn blocked_checkpoint_matches_every_mask_and_ignores_retry() {
        for retry in 0..=1 {
            for (flags, expected) in (0_i64..).zip(CHECKPOINT) {
                let actual = ccc_dispatch_state(1, flags, retry);
                assert_eq!(actual, expected, "flags {flags}, retry {retry}");
            }
        }
    }

    #[test]
    fn invalid_phases_are_rejected() {
        for phase in [i64::MIN, -1, 2, i64::MAX] {
            for flags in 0..=15 {
                for retry in 0..=1 {
                    let actual = ccc_dispatch_state(phase, flags, retry);
                    assert_eq!(actual, -1, "phase {phase}, flags {flags}");
                }
            }
        }
    }

    #[test]
    fn invalid_flags_are_rejected_per_phase() {
        for retry in 0..=1 {
            for flags in [i64::MIN, -1, 16, 17, i64::MAX] {
                let actual = ccc_dispatch_state(0, flags, retry);
                assert_eq!(actual, -1, "phase 0, flags {flags}");
            }
            for flags in (4..=16).chain([i64::MIN, -1, i64::MAX]) {
                let actual = ccc_dispatch_state(1, flags, retry);
                assert_eq!(actual, -1, "phase 1, flags {flags}");
            }
        }
    }

    #[test]
    fn invalid_retries_are_rejected_even_when_otherwise_ignored() {
        for retry in [i64::MIN, -1, 2, i64::MAX] {
            for (phase, max_flags) in [(0, 15), (1, 3)] {
                for flags in 0..=max_flags {
                    let actual = ccc_dispatch_state(phase, flags, retry);
                    assert_eq!(actual, -1, "phase {phase}, flags {flags}");
                }
            }
        }
    }
}
