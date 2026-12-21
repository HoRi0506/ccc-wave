#[unsafe(no_mangle)]
pub extern "C" fn ccc_queue_recovery(pending: i64, owned: i64, admitted: i64, matches: i64) -> i64 {
    if [pending, owned, admitted, matches]
        .iter()
        .any(|&flag| flag != 0 && flag != 1)
    {
        return 0;
    }
    if matches == 0 {
        0
    } else if admitted == 1 {
        1
    } else if pending == 0 {
        2
    } else if owned == 1 {
        3
    } else {
        4
    }
}

#[cfg(test)]
mod tests {
    use super::ccc_queue_recovery;

    #[test]
    fn all_flag_combinations_follow_decision_priority() {
        for (pending, owned, admitted, matches, expected) in [
            (0, 0, 0, 0, 0),
            (0, 0, 0, 1, 2),
            (0, 0, 1, 0, 0),
            (0, 0, 1, 1, 1),
            (0, 1, 0, 0, 0),
            (0, 1, 0, 1, 2),
            (0, 1, 1, 0, 0),
            (0, 1, 1, 1, 1),
            (1, 0, 0, 0, 0),
            (1, 0, 0, 1, 4),
            (1, 0, 1, 0, 0),
            (1, 0, 1, 1, 1),
            (1, 1, 0, 0, 0),
            (1, 1, 0, 1, 3),
            (1, 1, 1, 0, 0),
            (1, 1, 1, 1, 1),
        ] {
            assert_eq!(
                ccc_queue_recovery(pending, owned, admitted, matches),
                expected,
                "pending={pending}, owned={owned}, admitted={admitted}, matches={matches}"
            );
        }
    }

    #[test]
    fn invalid_flags_hold_before_every_other_decision() {
        for bits in 0_i64..16 {
            let flags = [bits & 1, (bits >> 1) & 1, (bits >> 2) & 1, (bits >> 3) & 1];
            for position in 0..flags.len() {
                for invalid in [i64::MIN, -1, 2, i64::MAX] {
                    let mut args = flags;
                    args[position] = invalid;
                    assert_eq!(
                        ccc_queue_recovery(args[0], args[1], args[2], args[3]),
                        0,
                        "{args:?}"
                    );
                }
            }
        }
    }
}
