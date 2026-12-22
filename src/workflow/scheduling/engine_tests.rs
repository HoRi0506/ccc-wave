use super::replay;
use crate::planning::ccc_ready;

const CHAIN_LO: i64 = 0x0402_0100;
const CHAIN_HI: i64 = 0x4020_1008;
const CHAIN_3: i64 = 0x0002_0100;

fn state(done: i64, busy: i64, next: i64, status: i64) -> Option<i64> {
    Some(done | (busy << 8) | (next << 16) | (status << 20))
}

#[test]
fn generated_dags_run_serially_and_restart_from_accepted_lanes() {
    for edges in 0_i64..64 {
        let deps = [0, edges & 1, (edges >> 1) & 3, edges >> 3];
        let lo = (deps[1] << 8) | (deps[2] << 16) | (deps[3] << 24);
        let mut events = Vec::new();
        for lane in 1..=4_u8 {
            let bit = 1_i64 << (lane - 1);
            let done = bit - 1;
            let idle = state(done, 0, i64::from(lane), 0);
            assert_eq!(replay(4, lo, 0, 0, 2, &events), idle, "{deps:?}");
            assert_eq!(replay(4, lo, 0, done, 2, &[]), idle, "{deps:?}");

            events.push(lane);
            let next = (lane + 1..=4)
                .find(|&other| deps[usize::from(other - 1)] & !done == 0)
                .unwrap_or(0);
            let running = state(done, bit, i64::from(next), 0);
            assert_eq!(replay(4, lo, 0, 0, 2, &events), running, "{deps:?}");
            assert_eq!(replay(4, lo, 0, done, 2, &[lane]), running, "{deps:?}");
            for other in lane + 1..=4 {
                let submitted = replay(4, lo, 0, done, 2, &[lane, other]);
                assert_eq!(submitted.is_some(), other == next, "{deps:?}");
            }
            events.push(16 + lane);
        }
        let finished = state(15, 0, 0, 1);
        assert_eq!(replay(4, lo, 0, 0, 2, &events), finished, "{deps:?}");
    }
}

#[test]
fn limits_bound_busy_lanes_and_release_slots() {
    let cases: &[(i64, &[u8], Option<i64>)] = &[
        (2, &[], state(0, 0, 1, 0)),
        (2, &[1], state(0, 0b01, 2, 0)),
        (2, &[1, 2], state(0, 0b11, 0, 0)),
        (2, &[1, 2, 3], None),
        (2, &[1, 2, 18], state(0b10, 0b01, 3, 0)),
        (2, &[1, 2, 18, 3], state(0b10, 0b101, 0, 0)),
        (3, &[1, 2], state(0, 0b11, 3, 0)),
        (3, &[1, 2, 3], state(0, 0b111, 0, 0)),
        (3, &[1, 2, 3, 4], None),
        (3, &[1, 2, 3, 17], state(0b001, 0b110, 4, 0)),
    ];
    for &(limit, events, expected) in cases {
        let actual = replay(4, 0, 0, 0, limit, events);
        assert_eq!(actual, expected, "limit {limit}, events {events:?}");
    }
}

#[test]
fn stops_drain_busy_lanes_with_status_precedence() {
    let cases: &[(&[u8], Option<i64>)] = &[
        (&[1, 2, 33], state(0, 0b10, 0, 2)),
        (&[1, 2, 33, 18], state(0b10, 0, 0, 2)),
        (&[1, 2, 33, 34], state(0, 0, 0, 2)),
        (&[1, 2, 33, 48, 49], state(0, 0b10, 0, 2)),
        (&[48], state(0, 0, 0, 3)),
        (&[1, 2, 48], state(0, 0b11, 0, 3)),
        (&[1, 2, 48, 17, 18], state(0b11, 0, 0, 3)),
        (&[1, 2, 49], state(0, 0b11, 0, 4)),
        (&[1, 2, 49, 17], state(0b01, 0b10, 0, 4)),
        (&[1, 2, 49, 17, 34], state(0b01, 0, 0, 2)),
        (&[48, 49], state(0, 0, 0, 4)),
        (&[49, 48], state(0, 0, 0, 4)),
        (&[1, 48, 49, 33], state(0, 0, 0, 2)),
    ];
    for &(events, expected) in cases {
        let actual = replay(3, 0, 0, 0, 2, events);
        assert_eq!(actual, expected, "events {events:?}");
    }
}

#[test]
fn stop_events_after_success_override_completion() {
    let cases: &[(&[u8], i64)] = &[
        (&[1, 17], 1),
        (&[1, 17, 48], 3),
        (&[1, 17, 49], 4),
        (&[1, 17, 48, 49], 4),
    ];
    for &(events, status) in cases {
        let actual = replay(1, 0, 0, 0, 2, events);
        assert_eq!(actual, state(1, 0, 0, status), "events {events:?}");
    }
}

#[test]
fn every_event_byte_is_validated_against_current_state() {
    for event in 0..=u8::MAX {
        let from_idle = replay(3, 0, 0, 0, 2, &[event]);
        let valid = matches!(event, 1 | 48 | 49);
        assert_eq!(from_idle.is_some(), valid, "idle, event {event}");

        let from_full = replay(3, 0, 0, 0, 2, &[1, 2, event]);
        let valid = matches!(event, 17 | 18 | 33 | 34 | 48 | 49);
        assert_eq!(from_full.is_some(), valid, "full, event {event}");
    }
}

#[test]
fn duplicate_and_late_events_are_rejected() {
    let cases: &[&[u8]] = &[
        &[1, 1],
        &[2, 1],
        &[1, 17, 1],
        &[1, 17, 17],
        &[1, 17, 33],
        &[1, 33, 33],
        &[1, 33, 17],
        &[1, 33, 1],
        &[1, 33, 2],
        &[48, 0],
        &[48, 1],
        &[49, 1],
        &[48, 17],
        &[48, 48],
        &[49, 49],
        &[48, 49, 48],
        &[49, 48, 49],
    ];
    for &events in cases {
        assert_eq!(replay(3, 0, 0, 0, 2, events), None, "events {events:?}");
    }
}

#[test]
fn accepted_lanes_seed_done_without_closure_check() {
    let cases: &[(i64, &[u8], Option<i64>)] = &[
        (0b000, &[1], state(0, 0b001, 0, 0)),
        (0b001, &[], state(0b001, 0, 2, 0)),
        (0b010, &[], state(0b010, 0, 1, 0)),
        (0b010, &[1, 17], state(0b011, 0, 3, 0)),
        (0b101, &[], state(0b101, 0, 2, 0)),
        (0b111, &[], state(0b111, 0, 0, 1)),
        (0b001, &[1], None),
        (0b001, &[17], None),
        (0b1000, &[], None),
        (1 << 32, &[], None),
        (-1, &[], None),
    ];
    for &(accepted, events, expected) in cases {
        let actual = replay(3, CHAIN_3, 0, accepted, 2, events);
        assert_eq!(actual, expected, "accepted {accepted}, {events:?}");
    }
}

#[test]
fn eight_lane_chain_restarts_at_every_completed_prefix() {
    let events: Vec<u8> = (1..=8).flat_map(|lane| [lane, 16 + lane]).collect();
    for completed in 0..=8_usize {
        let accepted = (1_i64 << completed) - 1;
        let suffix = &events[completed * 2..];
        let actual = replay(8, CHAIN_LO, CHAIN_HI, accepted, 3, suffix);
        assert_eq!(actual, state(0xff, 0, 0, 1), "completed {completed}");
    }
    let fifth_busy = replay(8, CHAIN_LO, CHAIN_HI, 0x0f, 3, &[5]);
    assert_eq!(fifth_busy, state(0x0f, 0x10, 0, 0));
    assert_eq!(replay(8, CHAIN_LO, CHAIN_HI, 0x0f, 3, &[5, 6]), None);
    let last_busy = replay(8, CHAIN_LO, CHAIN_HI, 0x7f, 3, &[8]);
    assert_eq!(last_busy, state(0x7f, 0x80, 0, 0));
    assert_eq!(replay(8, CHAIN_LO, CHAIN_HI, 0x100, 3, &[]), None);
}

#[test]
fn invalid_plan_sizes_and_limits_are_rejected() {
    for n in [-1, 0, 9] {
        assert_eq!(replay(n, 0, 0, 0, 2, &[]), None, "n {n}");
    }
    for limit in [-1, 0, 1, 4] {
        assert_eq!(replay(3, 0, 0, 0, limit, &[]), None, "limit {limit}");
    }
}

#[test]
fn dependency_on_missing_lane_is_rejected() {
    assert!(ccc_ready(1, 0b10, 0, 0, 0) < 0);
    assert_eq!(replay(1, 0b10, 0, 0, 2, &[]), None);
}

#[test]
fn cyclic_dependencies_are_valid_but_stalled() {
    for (n, lo) in [(1, 0x01), (2, 0x0102)] {
        assert_eq!(ccc_ready(n, lo, 0, 0, 0), 0, "n {n}, lo {lo:#x}");
        let actual = replay(n, lo, 0, 0, 2, &[]);
        assert_eq!(actual, state(0, 0, 0, 5), "n {n}, lo {lo:#x}");
    }
}
