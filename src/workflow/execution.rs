#[path = "collect_order.rs"]
mod collect_order;

fn valid_flags(values: &[i64]) -> bool {
    values.iter().all(|value| (0..=1).contains(value))
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_route(revision: i64, lanes: i64, bench: i64) -> i64 {
    if !(1..=255).contains(&revision) || !(1..=8).contains(&lanes) || !valid_flags(&[bench]) {
        return -1;
    }
    if revision == 1 && lanes >= 2 && bench == 0 {
        2
    } else {
        1
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_admit(rank: i64, active: i64, capacity: i64, stop: i64) -> i64 {
    if !(0..=7).contains(&rank)
        || !(0..=2).contains(&active)
        || !(1..=2).contains(&capacity)
        || !valid_flags(&[stop])
    {
        return -1;
    }
    if stop == 1 {
        0
    } else if rank == 0 && active < capacity {
        2
    } else {
        1
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_collect(failed: i64, prior: i64) -> i64 {
    if !valid_flags(&[failed, prior]) {
        return -1;
    }
    if failed == 0 {
        1
    } else if prior == 0 {
        2
    } else {
        0
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_after(error: i64, cancel: i64) -> i64 {
    if !valid_flags(&[error, cancel]) {
        return -1;
    }
    if error == 1 {
        2
    } else if cancel == 1 {
        1
    } else {
        0
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_end(error: i64, stopped: i64, unresolved: i64) -> i64 {
    if !valid_flags(&[error, stopped, unresolved]) {
        return -1;
    }
    if error == 1 {
        3
    } else if stopped == 1 {
        2
    } else if unresolved == 1 {
        1
    } else {
        0
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_peer(cancel: i64, marker: i64, phase: i64, valid: i64) -> i64 {
    if !valid_flags(&[cancel, marker, phase, valid]) {
        return -1;
    }
    if cancel == 1 || marker == 1 {
        0
    } else if phase == 1 && valid == 0 {
        2
    } else {
        1
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_diagnostic(model: i64, login: i64) -> i64 {
    if !valid_flags(&[model, login]) {
        return -1;
    }
    if model == 1 {
        2
    } else if login == 1 {
        1
    } else {
        0
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn assert_invalid_domains<const N: usize>(
        call: impl Fn([i64; N]) -> i64,
        baseline: [i64; N],
        bounds: [(i64, i64); N],
    ) {
        for (index, (low, high)) in bounds.into_iter().enumerate() {
            for invalid in [low - 1, high + 1, i64::MIN, i64::MAX] {
                let mut args = baseline;
                args[index] = invalid;
                assert_eq!(call(args), -1, "invalid argument {index}: {args:?}");
            }
        }
    }

    #[test]
    fn invalid_inputs_precede_every_decision() {
        assert_invalid_domains(
            |[r, l, b]| ccc_route(r, l, b),
            [1, 2, 0],
            [(1, 255), (1, 8), (0, 1)],
        );
        assert_invalid_domains(
            |[r, a, c, s]| ccc_admit(r, a, c, s),
            [0, 0, 1, 1],
            [(0, 7), (0, 2), (1, 2), (0, 1)],
        );
        assert_invalid_domains(|[f, p]| ccc_collect(f, p), [0, 1], [(0, 1); 2]);
        assert_invalid_domains(|[e, c]| ccc_after(e, c), [1, 1], [(0, 1); 2]);
        assert_invalid_domains(|[e, s, u]| ccc_end(e, s, u), [1, 1, 1], [(0, 1); 3]);
        assert_invalid_domains(
            |[c, m, p, v]| ccc_peer(c, m, p, v),
            [1, 1, 1, 1],
            [(0, 1); 4],
        );
        assert_invalid_domains(|[m, l]| ccc_diagnostic(m, l), [1, 1], [(0, 1); 2]);
    }

    #[test]
    fn route_revision_lane_and_bench_boundaries() {
        for (args, expected) in [
            ([1, 1, 0], 1),
            ([1, 2, 0], 2),
            ([1, 8, 0], 2),
            ([1, 2, 1], 1),
            ([1, 8, 1], 1),
            ([2, 2, 0], 1),
            ([255, 1, 0], 1),
            ([255, 8, 0], 1),
            ([255, 8, 1], 1),
        ] {
            let [revision, lanes, bench] = args;
            assert_eq!(ccc_route(revision, lanes, bench), expected, "{args:?}");
        }
    }

    #[test]
    fn admission_capacity_rank_and_stop_precedence() {
        for (args, expected) in [
            ([0, 0, 1, 0], 2),
            ([0, 1, 1, 0], 1),
            ([0, 2, 1, 0], 1),
            ([0, 0, 2, 0], 2),
            ([0, 1, 2, 0], 2),
            ([0, 2, 2, 0], 1),
            ([1, 0, 2, 0], 1),
            ([7, 0, 2, 0], 1),
            ([7, 2, 1, 0], 1),
            ([0, 0, 1, 1], 0),
            ([0, 1, 2, 1], 0),
            ([7, 2, 1, 1], 0),
        ] {
            let [rank, active, capacity, stop] = args;
            assert_eq!(
                ccc_admit(rank, active, capacity, stop),
                expected,
                "{args:?}"
            );
        }
    }

    #[test]
    fn collection_keeps_success_and_only_captures_first_error() {
        for (failed, prior, expected) in [(0, 0, 1), (0, 1, 1), (1, 0, 2), (1, 1, 0)] {
            assert_eq!(ccc_collect(failed, prior), expected);
        }
    }

    #[test]
    fn batch_error_precedes_cancellation() {
        for (error, cancel, expected) in [(0, 0, 0), (0, 1, 1), (1, 0, 2), (1, 1, 2)] {
            assert_eq!(ccc_after(error, cancel), expected);
        }
    }

    #[test]
    fn drain_error_precedes_cancellation_then_stall() {
        for (args, expected) in [
            ([0, 0, 0], 0),
            ([0, 0, 1], 1),
            ([0, 1, 0], 2),
            ([0, 1, 1], 2),
            ([1, 0, 0], 3),
            ([1, 0, 1], 3),
            ([1, 1, 0], 3),
            ([1, 1, 1], 3),
        ] {
            let [error, stopped, unresolved] = args;
            assert_eq!(ccc_end(error, stopped, unresolved), expected, "{args:?}");
        }
    }

    #[test]
    fn peer_stop_precedes_reply_validation() {
        for (args, expected) in [
            ([0, 0, 0, 0], 1),
            ([0, 0, 0, 1], 1),
            ([0, 0, 1, 0], 2),
            ([0, 0, 1, 1], 1),
            ([1, 0, 0, 1], 0),
            ([0, 1, 0, 1], 0),
            ([1, 0, 1, 0], 0),
            ([0, 1, 1, 0], 0),
            ([1, 1, 1, 0], 0),
            ([1, 1, 1, 1], 0),
        ] {
            let [cancel, marker, phase, valid] = args;
            assert_eq!(ccc_peer(cancel, marker, phase, valid), expected, "{args:?}");
        }
    }

    #[test]
    fn diagnostic_model_precedes_login() {
        for (model, login, expected) in [(0, 0, 0), (0, 1, 1), (1, 0, 2), (1, 1, 2)] {
            assert_eq!(ccc_diagnostic(model, login), expected);
        }
    }
}
