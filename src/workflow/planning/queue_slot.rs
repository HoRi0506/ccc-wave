#[unsafe(no_mangle)]
pub extern "C" fn ccc_queue_slot(
    rank: i64,
    active: i64,
    single: i64,
    collected: i64,
    stop: i64,
) -> i64 {
    if !(0..=7).contains(&rank)
        || !(0..=2).contains(&active)
        || !(0..=1).contains(&single)
        || !(0..=1).contains(&collected)
        || !(0..=1).contains(&stop)
    {
        return -1;
    }
    let capacity = if single == 1 || collected == 1 { 2 } else { 1 };
    crate::execution::ccc_admit(rank, active, capacity, stop)
}

#[cfg(test)]
mod tests {
    use super::ccc_queue_slot;

    #[test]
    fn all_192_valid_combinations_match_independent_expectations() {
        let mut checked = 0;
        for rank in 0..=7 {
            for active in 0..=2 {
                for single in 0..=1 {
                    for collected in 0..=1 {
                        for stop in 0..=1 {
                            let expected = if stop == 1 {
                                0
                            } else if rank == 0
                                && (active == 0 || (active == 1 && (single == 1 || collected == 1)))
                            {
                                2
                            } else {
                                1
                            };
                            assert_eq!(
                                ccc_queue_slot(rank, active, single, collected, stop),
                                expected,
                                "rank={rank}, active={active}, single={single}, collected={collected}, stop={stop}"
                            );
                            checked += 1;
                        }
                    }
                }
            }
        }
        assert_eq!(checked, 192);
    }

    #[test]
    fn positive_ranks_wait_even_with_free_capacity() {
        assert_eq!(ccc_queue_slot(1, 0, 0, 1, 0), 1);
        for rank in 1..=7 {
            for single in 0..=1 {
                for collected in 0..=1 {
                    assert_eq!(ccc_queue_slot(rank, 0, single, collected, 0), 1);
                    assert_eq!(ccc_queue_slot(rank, 1, single, collected, 0), 1);
                }
            }
        }
    }

    #[test]
    fn invalid_arguments_are_rejected_before_stop() {
        for stop in 0..=1 {
            for invalid in [i64::MIN, -1, 8, i64::MAX] {
                assert_eq!(ccc_queue_slot(invalid, 0, 0, 0, stop), -1);
            }
            for invalid in [i64::MIN, -1, 3, i64::MAX] {
                assert_eq!(ccc_queue_slot(0, invalid, 0, 0, stop), -1);
            }
            for invalid in [i64::MIN, -1, 2, i64::MAX] {
                for other in 0..=1 {
                    assert_eq!(ccc_queue_slot(0, 0, invalid, other, stop), -1);
                    assert_eq!(ccc_queue_slot(0, 0, other, invalid, stop), -1);
                }
            }
        }
        for invalid in [i64::MIN, -1, 2, i64::MAX] {
            assert_eq!(ccc_queue_slot(0, 0, 0, 0, invalid), -1);
        }
    }
}
