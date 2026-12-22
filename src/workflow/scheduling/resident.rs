use std::cell::Cell;

use super::QueueState;

thread_local! {
    static RESIDENT: Cell<Option<QueueState>> = const { Cell::new(None) };
}

/// Consume the prediction before doing any fallible work.
/// A mismatch discards all previous authority, including the cached ready mask.
fn take_matching(n: i64, lo: i64, hi: i64, done: i64, running: i64) -> Option<QueueState> {
    RESIDENT
        .try_with(Cell::take)
        .ok()
        .flatten()
        .filter(|state| {
            (state.n, state.lo, state.hi, state.done, state.running) == (n, lo, hi, done, running)
        })
}

pub(crate) fn resume(n: i64, lo: i64, hi: i64, done: i64, running: i64) -> Option<QueueState> {
    take_matching(n, lo, hi, done, running).or_else(|| QueueState::new(n, lo, hi, done, running))
}

pub(crate) fn invalidate() {
    // Storage is optional during TLS teardown; try_with never panics for destroyed TLS.
    let _ = RESIDENT.try_with(|cell| cell.set(None));
}

/// Only an exact two-running prediction authorizes a resident third submission.
/// Standalone scalar queries validate directly and never seed resident storage.
pub(crate) fn ready_pick(n: i64, lo: i64, hi: i64, done: i64, running: i64) -> i64 {
    let state =
        take_matching(n, lo, hi, done, running).filter(|state| state.running.count_ones() == 2);
    let mask = match state {
        Some(state) => state.ready,
        None => crate::planning::ccc_ready(n, lo, hi, done, running),
    };
    let picked = if mask < 0 {
        -1
    } else if mask == 0 {
        0
    } else {
        (mask << 4) | (i64::from(mask.trailing_zeros()) + 1)
    };
    if let Some(mut state) = state {
        let number = picked & 0xf;
        if number != 0 {
            let submitted = 1_i64 << (number - 1);
            state.running |= submitted;
            state.ready &= !submitted;
        }
        retain(state);
    }
    picked
}

fn retain(state: QueueState) {
    if state.running == 0 || state.done == (1_i64 << state.n) - 1 {
        invalidate();
    } else {
        // A destroyed TLS slot merely disables reuse for this call.
        let _ = RESIDENT.try_with(|cell| cell.set(Some(state)));
    }
}

/// Compute the pair from validated state and retain only its numeric prediction.
pub(crate) fn dispatch(mut state: QueueState) -> i64 {
    let pair = state.dispatch_pair();
    let mut submitted = 0_i64;
    for shift in [0, 4] {
        let number = (pair >> shift) & 0xf;
        if number != 0 {
            submitted |= 1_i64 << (number - 1);
        }
    }
    state.running |= submitted;
    state.ready &= !submitted;
    retain(state);
    pair
}

#[cfg(test)]
pub(crate) fn has_cached_state() -> bool {
    RESIDENT.with(|cell| cell.get().is_some())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn seed(n: i64, lo: i64, hi: i64, done: i64, running: i64) -> i64 {
        dispatch(resume(n, lo, hi, done, running).expect("valid input"))
    }

    #[test]
    fn exact_predictions_are_reused_across_dispatch_and_completion() {
        invalidate();
        assert_eq!(seed(4, 0, 0, 0, 0), 0xf21);
        let state = take_matching(4, 0, 0, 0, 3).expect("actual resident hit");
        assert_eq!(state.ready, 0xc);
        assert_eq!(dispatch(state), 0xc00);
        let state = take_matching(4, 0, 0, 0, 3).expect("repeat dispatch hit");
        let state = state.complete(1).expect("lane one completes");
        assert_eq!(dispatch(state), 0xc03);
        let state = take_matching(4, 0, 0, 1, 6).expect("completion prediction hit");
        assert_eq!(state.ready, 8);
        let state = state.complete(2).expect("lane two completes");
        assert_eq!(dispatch(state), 0x804);
        let state = take_matching(4, 0, 0, 3, 12).expect("second completion hit");
        assert_eq!(state.ready, 0);
        assert!(!has_cached_state());
        assert_eq!(seed(4, 0, 0, 0, 0), 0xf21);
        assert_eq!(ready_pick(4, 0, 0, 0, 3), 0xc3);
        let state = take_matching(4, 0, 0, 0, 7).expect("third-pick prediction hit");
        assert_eq!(state.ready, 8);
        assert_eq!(dispatch(state), 0x800);
        assert_eq!(ready_pick(4, 0, 0, 0, 7), 0x84);
        assert!(!has_cached_state());
        assert_eq!(seed(2, 0, 0, 0, 0), 0x321);
        assert_eq!(ready_pick(2, 0, 0, 0, 3), 0);
        assert!(take_matching(2, 0, 0, 0, 3).is_some());
    }

    #[test]
    fn dependency_ready_masks_exclude_predicted_submissions() {
        invalidate();
        assert_eq!(seed(3, 0x010100, 0, 0, 0), 0x101);
        let state = take_matching(3, 0x010100, 0, 0, 1).expect("initial hit");
        assert_eq!(state.ready, 0);
        assert_eq!(
            dispatch(state.complete(1).expect("valid completion")),
            0x632
        );
        let state = take_matching(3, 0x010100, 0, 1, 6).expect("unlocked lanes hit");
        assert_eq!(state.ready, 0);
        assert_eq!(state.dispatch_pair(), 0);
    }

    #[test]
    fn replanning_with_same_masks_recomputes_graph_eligibility() {
        invalidate();
        assert_eq!(seed(4, 0, 0, 0, 0), 0xf21);
        // Lane 3 now depends on running lane 1, leaving only lane 4 eligible.
        let state = resume(4, 0x0001_0000, 0, 0, 3).expect("valid replan");
        assert_eq!(state.ready, 8);
        assert!(!has_cached_state());
        assert_eq!(dispatch(state), 0x800);
        let state = take_matching(4, 0x0001_0000, 0, 0, 3).expect("replanned graph hit");
        assert_eq!(state.ready, 8);
        let state = state.complete(2).expect("lane two completes");
        assert_eq!(dispatch(state), 0x804);
        let state = take_matching(4, 0x0001_0000, 0, 2, 9).expect("completion prediction hit");
        assert_eq!(state.ready, 0);
    }

    #[test]
    fn every_identity_component_must_match_before_reuse() {
        let changed = [
            (7, 0, 0, 0, 3),
            (8, 0x0100, 0, 0, 3),
            (8, 0, 1, 0, 3),
            (8, 0, 0, 4, 3),
            (8, 0, 0, 0, 0),
            (8, 0, 0, 0, 1),
            (8, 0, 0, 0, 7),
        ];
        for (n, lo, hi, done, running) in changed {
            seed(8, 0, 0, 0, 0);
            assert!(take_matching(n, lo, hi, done, running).is_none());
            assert!(!has_cached_state());
            seed(8, 0, 0, 0, 0);
            let state = resume(n, lo, hi, done, running).expect("reconstructed input");
            let expected = QueueState::new(n, lo, hi, done, running).unwrap();
            assert_eq!(state.dispatch_pair(), expected.dispatch_pair());
            assert_eq!(state.ready, expected.ready);
            assert!(!has_cached_state());
        }
    }

    #[test]
    fn interleaved_schedulers_replace_each_others_prediction() {
        invalidate();
        assert_eq!(seed(4, 0, 0, 0, 0), 0xf21);
        assert_eq!(seed(3, 0, 0, 0, 0), 0x721);
        assert!(take_matching(4, 0, 0, 0, 3).is_none());
        assert!(!has_cached_state());
        assert_eq!(seed(4, 0, 0, 0, 3), 0xc00);
        assert!(take_matching(3, 0, 0, 0, 3).is_none());
        assert_eq!(seed(3, 0, 0, 0, 3), 0x400);
        let state = take_matching(3, 0, 0, 0, 3).expect("current scheduler hit");
        assert_eq!(state.ready, 4);
    }

    #[test]
    fn arbitrary_masks_keep_dispatch_semantics_and_completion_checks() {
        invalidate();
        assert_eq!(seed(4, 0, 0, 1, 7), 0x800);
        let state = take_matching(4, 0, 0, 1, 7).expect("overlapping masks hit");
        assert_eq!(state.ready, 8);
        assert!(state.complete(2).is_none());
        assert_eq!(seed(8, 0, 0, 0, 255), 0);
        let state = take_matching(8, 0, 0, 0, 255).expect("full running mask hit");
        assert_eq!(state.ready, 0);
        assert!(state.complete(1).is_none());
    }

    #[test]
    fn scheduler_threads_have_independent_resident_slots() {
        invalidate();
        assert_eq!(seed(8, 0, 0, 0, 0), 0xff21);
        std::thread::spawn(|| {
            assert!(!has_cached_state());
            assert_eq!(seed(2, 0, 0, 0, 0), 0x321);
            assert_eq!(ready_pick(2, 0, 0, 0, 3), 0);
            let state = take_matching(2, 0, 0, 0, 3).expect("child thread hit");
            assert_eq!(state.ready, 0);
            dispatch(state);
        })
        .join()
        .expect("child thread succeeds");
        let state = take_matching(8, 0, 0, 0, 3).expect("parent prediction survives");
        assert_eq!(state.ready, 0xfc);
    }
}
