fn is_bool(value: i64) -> bool {
    matches!(value, 0 | 1)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_retry(stage: i64, status: i64, ody: i64, attempts: i64) -> i64 {
    if !(0..=2).contains(&stage)
        || !(0..=3).contains(&status)
        || !(0..=3).contains(&ody)
        || !is_bool(attempts)
        || (stage == 0) != (status == 0)
        || (stage != 0 && attempts == 0)
    {
        return -1;
    }

    if stage != 0 {
        return match (stage, status) {
            (_, 3) => stage,
            (2, 2) => 3,
            _ => 0,
        };
    }

    if ody == 2 {
        4
    } else if attempts == 1 || ody == 1 {
        5
    } else {
        0
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_history(
    revision_ok: i64,
    scope_ok: i64,
    mode_ok: i64,
    root_ok: i64,
    title_ok: i64,
) -> i64 {
    let flags = [revision_ok, scope_ok, mode_ok, root_ok, title_ok];
    if !flags.into_iter().all(is_bool) {
        return -1;
    }
    i64::from(flags.into_iter().all(|flag| flag == 1))
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_delivery(present: i64, result: i64, older: i64) -> i64 {
    if !is_bool(present) || !(0..=2).contains(&result) || !is_bool(older) {
        return -1;
    }
    if present == 0 {
        return 0;
    }
    if result == 2 {
        return 2;
    }
    if older == 1 {
        return 0;
    }
    if result == 1 { 1 } else { 2 }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_connection(state: i64, session: i64, attempted: i64) -> i64 {
    if !(0..=2).contains(&state) || !is_bool(session) || !is_bool(attempted) {
        return -1;
    }
    if session == 0 {
        0
    } else if state == 1 {
        1
    } else if state == 2 && attempted == 0 {
        2
    } else {
        3
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn assert_invalid_arguments<const N: usize>(
        call: impl Fn([i64; N]) -> i64,
        valid: [i64; N],
        maxima: [i64; N],
    ) {
        for (index, maximum) in maxima.into_iter().enumerate() {
            for invalid in [i64::MIN, -1, maximum + 1, i64::MAX] {
                let mut arguments = valid;
                arguments[index] = invalid;
                assert_eq!(call(arguments), -1, "arguments: {arguments:?}");
            }
        }
    }

    #[test]
    fn retry_without_active_attempt() {
        let expected = [[0, 5], [5, 5], [4, 4], [0, 5]];
        for ody in 0..=3 {
            for attempts in 0..=1 {
                assert_eq!(
                    ccc_retry(0, 0, ody, attempts),
                    expected[ody as usize][attempts as usize]
                );
            }
        }
    }

    #[test]
    fn retry_active_attempt_takes_precedence() {
        let expected = [[0, 0, 1], [0, 3, 2]];
        for stage in 1..=2 {
            for status in 1..=3 {
                for ody in 0..=3 {
                    assert_eq!(
                        ccc_retry(stage, status, ody, 1),
                        expected[(stage - 1) as usize][(status - 1) as usize]
                    );
                }
            }
        }
    }

    #[test]
    fn retry_rejects_inconsistent_presence() {
        for stage in 0..=2 {
            for status in 0..=3 {
                for ody in 0..=3 {
                    for attempts in 0..=1 {
                        if (stage == 0) != (status == 0) || (stage != 0 && attempts == 0) {
                            assert_eq!(ccc_retry(stage, status, ody, attempts), -1);
                        }
                    }
                }
            }
        }
    }

    #[test]
    fn history_requires_every_flag() {
        for mask in 0_i64..32 {
            assert_eq!(
                ccc_history(
                    mask & 1,
                    (mask >> 1) & 1,
                    (mask >> 2) & 1,
                    (mask >> 3) & 1,
                    (mask >> 4) & 1,
                ),
                i64::from(mask == 31)
            );
        }
    }

    #[test]
    fn delivery_precedence() {
        let expected = [[2, 0], [1, 0], [2, 2]];
        for result in 0..=2 {
            for older in 0..=1 {
                assert_eq!(ccc_delivery(0, result, older), 0);
                assert_eq!(
                    ccc_delivery(1, result, older),
                    expected[result as usize][older as usize]
                );
            }
        }
    }

    #[test]
    fn connection_precedence() {
        let expected = [[[0, 0], [3, 3]], [[0, 0], [1, 1]], [[0, 0], [2, 3]]];
        for state in 0..=2 {
            for session in 0..=1 {
                for attempted in 0..=1 {
                    assert_eq!(
                        ccc_connection(state, session, attempted),
                        expected[state as usize][session as usize][attempted as usize]
                    );
                }
            }
        }
    }

    #[test]
    fn invalid_arguments_override_policy_shortcuts() {
        assert_invalid_arguments(
            |[stage, status, ody, attempts]| ccc_retry(stage, status, ody, attempts),
            [0, 0, 0, 0],
            [2, 3, 3, 1],
        );
        for flags in [[0; 5], [1; 5]] {
            assert_invalid_arguments(
                |[revision, scope, mode, root, title]| {
                    ccc_history(revision, scope, mode, root, title)
                },
                flags,
                [1; 5],
            );
        }
        for present in 0..=1 {
            assert_invalid_arguments(
                |[present, result, older]| ccc_delivery(present, result, older),
                [present, 2, 1],
                [1, 2, 1],
            );
        }
        for session in 0..=1 {
            assert_invalid_arguments(
                |[state, session, attempted]| ccc_connection(state, session, attempted),
                [1, session, 0],
                [2, 1, 1],
            );
        }
    }
}
