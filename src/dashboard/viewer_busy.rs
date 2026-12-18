/// Decide whether a viewer frame blocks handoff. Each flag must be 0 or 1.
pub fn busy(active: i64, started: i64, terminal: i64) -> i64 {
    if ![active, started, terminal]
        .iter()
        .all(|&flag| matches!(flag, 0 | 1))
    {
        return -1;
    }
    i64::from(active == 1 || (started == 1 && terminal == 0))
}

#[cfg(test)]
mod tests {
    use super::busy;

    #[test]
    fn exhaustive_boolean_truth_table() {
        for (active, started, terminal, expected) in [
            (0, 0, 0, 0),
            (0, 0, 1, 0),
            (0, 1, 0, 1),
            (0, 1, 1, 0),
            (1, 0, 0, 1),
            (1, 0, 1, 1),
            (1, 1, 0, 1),
            (1, 1, 1, 1),
        ] {
            assert_eq!(busy(active, started, terminal), expected);
        }
    }

    #[test]
    fn invalid_flags_are_rejected_in_every_position_and_combination() {
        let values = [i64::MIN, -2, -1, 0, 1, 2, 3, i64::MAX];
        for active in values {
            for started in values {
                for terminal in values {
                    if [active, started, terminal]
                        .iter()
                        .any(|&flag| flag != 0 && flag != 1)
                    {
                        assert_eq!(
                            busy(active, started, terminal),
                            -1,
                            "active={active}, started={started}, terminal={terminal}"
                        );
                    }
                }
            }
        }
    }
}
