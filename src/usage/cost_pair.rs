/// Actual and uncached costs in the ABI's 1e-7 USD unit, in C field order.
#[repr(C)]
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct CostPair {
    pub actual: i64,
    pub baseline: i64,
}

/// Return actual and fully uncached costs for the same model, total and output.
/// Both fields are -1 if either cost is invalid. The caller computes signed
/// savings as `baseline - actual`, which may be negative.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_cost_pair(
    model: i64,
    total: i64,
    cached: i64,
    output: i64,
    write: i64,
    hour: i64,
) -> CostPair {
    let actual = super::cost(model, total, cached, output, write, hour);
    let baseline = super::cost(model, total, 0, output, 0, 0);
    if actual < 0 || baseline < 0 {
        CostPair {
            actual: -1,
            baseline: -1,
        }
    } else {
        CostPair { actual, baseline }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const MAX_COUNT: i64 = super::super::MAX_COUNT;
    const INVALID: CostPair = CostPair {
        actual: -1,
        baseline: -1,
    };

    #[test]
    fn c_layout_has_two_ordered_i64_fields() {
        assert_eq!(std::mem::size_of::<CostPair>(), 16);
        assert_eq!(
            std::mem::align_of::<CostPair>(),
            std::mem::align_of::<i64>()
        );
        assert_eq!(std::mem::offset_of!(CostPair, actual), 0);
        assert_eq!(std::mem::offset_of!(CostPair, baseline), 8);
    }

    #[test]
    fn both_models_and_zero_counts() {
        for model in [1, 2] {
            assert_eq!(
                ccc_cost_pair(model, 0, 0, 0, 0, 0),
                CostPair {
                    actual: 0,
                    baseline: 0,
                }
            );
        }
        for (model, hour, actual, baseline) in [(1, 0, 2_770, 3_000), (2, 10, 5_840, 6_000)] {
            assert_eq!(
                ccc_cost_pair(model, 100, 20, 10, 30, hour),
                CostPair { actual, baseline }
            );
        }
    }

    #[test]
    fn maximum_counts() {
        for (model, cached, write, hour, actual, baseline) in [
            (1, MAX_COUNT, 0, 0, 152_000_000_000, 190_000_000_000),
            (1, 0, MAX_COUNT, 0, 200_000_000_000, 190_000_000_000),
            (2, MAX_COUNT, 0, 0, 202_000_000_000, 240_000_000_000),
            (2, 0, MAX_COUNT, MAX_COUNT, 280_000_000_000, 240_000_000_000),
        ] {
            assert_eq!(
                ccc_cost_pair(model, MAX_COUNT, cached, MAX_COUNT, write, hour),
                CostPair { actual, baseline }
            );
        }
    }

    #[test]
    fn invalid_count_bounds_and_models() {
        for model in [1, 2] {
            for index in 0..5 {
                for invalid in [i64::MIN, -1, MAX_COUNT + 1, i64::MAX] {
                    let mut counts = [0; 5];
                    counts[index] = invalid;
                    assert_eq!(
                        ccc_cost_pair(model, counts[0], counts[1], counts[2], counts[3], counts[4]),
                        INVALID
                    );
                }
            }
        }
        for model in [i64::MIN, -1, 0, 3, i64::MAX] {
            assert_eq!(ccc_cost_pair(model, 0, 0, 0, 0, 0), INVALID);
        }
    }

    #[test]
    fn invalid_actual_also_invalidates_valid_baseline() {
        for (model, cached, write, hour) in [
            (1, 11, 0, 0),
            (2, 11, 0, 0),
            (1, 0, 11, 0),
            (2, 0, 11, 0),
            (1, 6, 5, 0),
            (2, 6, 5, 0),
            (1, 0, 5, 6),
            (2, 0, 5, 6),
            (1, 0, 1, 1),
        ] {
            assert!(super::super::cost(model, 10, 0, 1, 0, 0) >= 0);
            assert_eq!(super::super::cost(model, 10, cached, 1, write, hour), -1);
            assert_eq!(ccc_cost_pair(model, 10, cached, 1, write, hour), INVALID);
        }
    }

    #[test]
    fn threshold_uses_original_total_for_both_costs() {
        for (total, actual, baseline) in [
            (272_000, 5_440_086, 5_440_100),
            (272_001, 10_880_162, 10_880_190),
        ] {
            assert_eq!(
                ccc_cost_pair(1, total, 1, 1, 1, 0),
                CostPair { actual, baseline }
            );
        }
    }

    #[test]
    fn ttl_and_signed_negative_savings() {
        for (hour, actual) in [(0, 5_540), (10, 5_840), (30, 6_440)] {
            assert_eq!(
                ccc_cost_pair(2, 100, 20, 10, 30, hour),
                CostPair {
                    actual,
                    baseline: 6_000,
                }
            );
        }
        let pair = ccc_cost_pair(2, 10, 0, 0, 10, 10);
        assert_eq!(pair.actual, 800);
        assert_eq!(pair.baseline, 400);
        assert_eq!(pair.baseline - pair.actual, -400);
        assert_eq!(ccc_cost_pair(1, 10, 0, 0, 10, 10), INVALID);
    }

    #[test]
    fn parity_with_existing_cost() {
        for model in [1, 2] {
            for total in [0, 1, 272_000, 272_001, MAX_COUNT] {
                for output in [0, 1, MAX_COUNT] {
                    for cached in [0, total / 2, total] {
                        for write in [0, total / 2, total] {
                            for hour in [0, write / 2, write] {
                                let actual =
                                    super::super::cost(model, total, cached, output, write, hour);
                                let baseline = super::super::cost(model, total, 0, output, 0, 0);
                                let expected = if actual < 0 || baseline < 0 {
                                    INVALID
                                } else {
                                    CostPair { actual, baseline }
                                };
                                assert_eq!(
                                    ccc_cost_pair(model, total, cached, output, write, hour),
                                    expected
                                );
                            }
                        }
                    }
                }
            }
        }
    }
}
