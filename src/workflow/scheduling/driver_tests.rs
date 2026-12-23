//! Scripted-callback contract tests for the synchronous queue driver.

use super::driver::ccc_queue_drive;
use std::cell::RefCell;
use std::collections::VecDeque;

const CANCEL: i64 = 0;
const GATE: i64 = 1;
const PERSIST: i64 = 2;
const LAUNCH: i64 = 3;
const WAIT: i64 = 4;

const COMPLETED: i64 = 1 << 20;
const FAILED: i64 = 2 << 20;
const CANCELLED: i64 = 3 << 20;
const INTERRUPTED: i64 = 4 << 20;

#[derive(Default)]
struct Script {
    /// Wait results; an unscripted wait returns -1 so a runaway loop fails closed.
    waits: VecDeque<i64>,
    /// Gate results; open once exhausted.
    gates: VecDeque<i64>,
    /// Cancellation is reported from this many completed waits onwards.
    cancel_after_waits: Option<usize>,
    fail_persist: Option<i64>,
    fail_launch: Option<i64>,
    calls: Vec<(i64, i64)>,
}

impl Script {
    fn waits(masks: &[i64]) -> Self {
        Self {
            waits: masks.iter().copied().collect(),
            ..Self::default()
        }
    }

    fn args(&self, op: i64) -> Vec<i64> {
        let matching = self.calls.iter().filter(|call| call.0 == op);
        matching.map(|call| call.1).collect()
    }

    fn respond(&mut self, op: i64, arg: i64) -> i64 {
        let waited = self.args(WAIT).len();
        self.calls.push((op, arg));
        match op {
            CANCEL => i64::from(self.cancel_after_waits.is_some_and(|after| waited >= after)),
            GATE => self.gates.pop_front().unwrap_or(0),
            PERSIST => -i64::from(self.fail_persist == Some(arg)),
            LAUNCH => -i64::from(self.fail_launch == Some(arg)),
            WAIT => self.waits.pop_front().unwrap_or(-1),
            _ => -1,
        }
    }
}

thread_local! {
    static SCRIPT: RefCell<Script> = RefCell::new(Script::default());
}

extern "C" fn scripted(op: i64, arg: i64) -> i64 {
    SCRIPT.with(|script| script.borrow_mut().respond(op, arg))
}

/// Drives `n` independent lanes and returns the result with the recorded script.
fn drive(n: i64, accepted: i64, limit: i64, script: Script) -> (i64, Script) {
    SCRIPT.with(|slot| *slot.borrow_mut() = script);
    let result = ccc_queue_drive(n, 0, 0, accepted, limit, Some(scripted));
    let script = SCRIPT.with(|slot| slot.take());
    for (index, &(op, arg)) in script.calls.iter().enumerate() {
        if op == LAUNCH {
            // Every launch must directly follow its own persisted intent.
            assert_eq!(script.calls[index - 1], (PERSIST, arg));
        }
        assert!(op != CANCEL || arg == 0, "unused argument must be zero");
    }
    (result, script)
}

#[test]
fn three_independent_lanes_complete() {
    let (result, script) = drive(3, 0, 3, Script::waits(&[7]));
    assert_eq!(result, COMPLETED | 7);
    assert_eq!(script.args(PERSIST), [0, 1, 2, 3, 17, 18, 19]);
    assert_eq!(script.args(LAUNCH), [1, 2, 3]);
    assert_eq!(script.args(WAIT), [0]);
}

#[test]
fn eight_lanes_respect_the_limit() {
    let (result, script) = drive(8, 0, 3, Script::waits(&[0x07, 0x38, 0xc0]));
    assert_eq!(result, COMPLETED | 0xff);
    assert_eq!(
        script.args(PERSIST),
        [0, 1, 2, 3, 17, 18, 19, 4, 5, 6, 20, 21, 22, 7, 8, 23, 24]
    );
    assert_eq!(script.args(WAIT), [0, 0, 0]);
}

#[test]
fn accepted_lanes_are_not_relaunched() {
    let (result, script) = drive(3, 1, 2, Script::waits(&[6]));
    assert_eq!(result, COMPLETED | 7);
    assert_eq!(script.args(PERSIST), [0, 2, 3, 18, 19]);
    assert_eq!(script.args(LAUNCH), [2, 3]);
}

#[test]
fn failure_cancels_once_and_drains_without_new_launch() {
    // The draining lane either succeeds or fails; neither repeats the cancel event.
    for (drained, done, event) in [(2, 2, 18), (2 << 8, 0, 34)] {
        let (result, script) = drive(3, 0, 2, Script::waits(&[1 << 8, drained]));
        assert_eq!(result, FAILED | done);
        assert_eq!(script.args(PERSIST), [0, 1, 2, 33, 48, event]);
        assert_eq!(script.args(LAUNCH), [1, 2]);
        assert_eq!(script.args(WAIT), [0, 2]);
    }
}

#[test]
fn mixed_batch_is_recorded_in_lane_order_before_cancel() {
    let (result, script) = drive(4, 0, 3, Script::waits(&[2 | (1 << 8), 4]));
    assert_eq!(result, FAILED | 6);
    assert_eq!(script.args(PERSIST), [0, 1, 2, 3, 33, 18, 48, 19]);
    assert_eq!(script.args(LAUNCH), [1, 2, 3]);
}

#[test]
fn initial_cancellation_launches_nothing() {
    let script = Script {
        cancel_after_waits: Some(0),
        ..Script::default()
    };
    let (result, script) = drive(3, 0, 3, script);
    assert_eq!(result, CANCELLED);
    assert_eq!(script.calls.first(), Some(&(PERSIST, 0)));
    assert_eq!(script.args(PERSIST), [0, 48]);
    assert!(script.args(LAUNCH).is_empty());
    assert!(script.args(WAIT).is_empty());
}

#[test]
fn later_cancellation_drains_busy_lane() {
    let script = Script {
        cancel_after_waits: Some(1),
        ..Script::waits(&[1, 2])
    };
    let (result, script) = drive(3, 0, 2, script);
    assert_eq!(result, CANCELLED | 3);
    assert_eq!(script.args(PERSIST), [0, 1, 2, 17, 48, 18]);
    assert_eq!(script.args(LAUNCH), [1, 2]);
    assert_eq!(script.args(WAIT), [0, 2]);
}

#[test]
fn blocked_gate_waits_then_retries() {
    let script = Script {
        gates: VecDeque::from([0, 1, 0]),
        ..Script::waits(&[0, 3])
    };
    let (result, script) = drive(2, 0, 2, script);
    assert_eq!(result, COMPLETED | 3);
    assert_eq!(script.args(PERSIST), [0, 1, 2, 17, 18]);
    assert_eq!(script.args(GATE), [1, 2, 2]);
    assert_eq!(script.args(WAIT), [1, 0]);
}

#[test]
fn gate_stop_records_its_reason() {
    for (gate, event, status) in [(2, 48, CANCELLED), (3, 49, INTERRUPTED)] {
        let script = Script {
            gates: VecDeque::from([0, gate]),
            ..Script::waits(&[1])
        };
        let (result, script) = drive(2, 0, 2, script);
        assert_eq!(result, status | 1, "gate {gate}");
        assert_eq!(script.args(PERSIST), [0, 1, event, 17], "gate {gate}");
        assert_eq!(script.args(LAUNCH), [1], "gate {gate}");
        assert_eq!(script.args(WAIT), [2], "gate {gate}");
    }
}

#[test]
fn invalid_wait_masks_fail_before_any_mutation() {
    // Callback error, idle lane, mixed idle lane, overlap, idle failure, high bits.
    for mask in [-1, 4, 5, 1 | (1 << 8), 4 << 8, 1 << 16] {
        let (result, script) = drive(3, 0, 2, Script::waits(&[mask]));
        assert_eq!(result, -1, "mask {mask}");
        assert_eq!(script.args(PERSIST), [0, 1, 2], "mask {mask}");
        assert_eq!(script.args(LAUNCH), [1, 2], "mask {mask}");
        assert_eq!(script.args(WAIT), [0], "mask {mask}");
    }
}

#[test]
fn empty_mask_is_only_a_notification_before_draining() {
    let (result, script) = drive(1, 0, 2, Script::waits(&[0, 1]));
    assert_eq!(result, COMPLETED | 1);
    assert_eq!(script.args(PERSIST), [0, 1, 17]);

    let (result, script) = drive(3, 0, 2, Script::waits(&[1 << 8, 0]));
    assert_eq!(result, -1);
    assert_eq!(script.args(PERSIST), [0, 1, 2, 33, 48]);
    assert_eq!(script.args(WAIT), [0, 2]);
}

#[test]
fn persist_failure_stops_before_dispatch() {
    let cases: [(i64, &[i64], &[i64]); 3] = [
        (0, &[0], &[]),
        (1, &[0, 1], &[]),
        (17, &[0, 1, 2, 17], &[1, 2]),
    ];
    for (event, persisted, launched) in cases {
        let script = Script {
            fail_persist: Some(event),
            ..Script::waits(&[1])
        };
        let (result, script) = drive(3, 0, 2, script);
        assert_eq!(result, -1, "event {event}");
        assert_eq!(script.args(PERSIST), persisted, "event {event}");
        assert_eq!(script.args(LAUNCH), launched, "event {event}");
        assert_eq!(script.calls.last(), Some(&(PERSIST, event)));
    }
}

#[test]
fn launch_failure_stops_immediately() {
    let script = Script {
        fail_launch: Some(1),
        ..Script::default()
    };
    let (result, script) = drive(3, 0, 3, script);
    assert_eq!(result, -1);
    assert_eq!(script.args(PERSIST), [0, 1]);
    assert_eq!(script.calls.last(), Some(&(LAUNCH, 1)));
}

#[test]
fn invalid_arguments_never_reach_the_callback() {
    for (n, limit) in [(9, 3), (-1, 3), (3, 1), (3, 4)] {
        let (result, script) = drive(n, 0, limit, Script::default());
        assert_eq!(result, -1, "n {n} limit {limit}");
        assert!(script.calls.is_empty(), "n {n} limit {limit}");
    }
    assert_eq!(ccc_queue_drive(3, 0, 0, 0, 3, None), -1);
}
