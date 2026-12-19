#[path = "cost_pair.rs"]
mod cost_pair;

const MAX_COUNT: i64 = 1_000_000_000;
const COST_LIMIT: i64 = 9_000_000_000_000_000;

pub fn cost(model: i64, total: i64, cached: i64, output: i64, write: i64, hour: i64) -> i64 {
    if [total, cached, output, write, hour]
        .iter()
        .any(|count| !(0..=MAX_COUNT).contains(count))
        || cached + write > total
        || hour > write
    {
        return -1;
    }

    let (fresh_rate, read_rate, output_rate, write5_rate, write60_rate) = match model {
        1 if hour != 0 => return -1,
        1 if total >= 272_001 => (40, 2, 150, 50, 0),
        1 => (20, 1, 100, 25, 0),
        2 => (40, 2, 200, 50, 80),
        _ => return -1,
    };

    // Counts are bounded above, so every product and their sum fit in i64.
    // Rates already use the ABI's 1e-7 USD unit; no conversion is needed.
    (total - cached - write) * fresh_rate
        + cached * read_rate
        + output * output_rate
        + (write - hour) * write5_rate
        + hour * write60_rate
}

/// Sum a bounded batch of costs, including the prior total.
///
/// # Safety
/// If the argument checks succeed, `ptr` must refer to a live allocation
/// containing at least `n` initialized, readable `i64` values. The allocation
/// must remain valid and must not be mutated for the duration of this call.
/// The pointer is borrowed synchronously and is never retained.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_cost_sum(prior: i64, n: i64, ptr: *const i64) -> i64 {
    if !(0..=COST_LIMIT).contains(&prior) || !(1..=256).contains(&n) {
        return -1;
    }
    let count = n as usize;
    let address = ptr.addr();
    if ptr.is_null()
        || !address.is_multiple_of(std::mem::align_of::<i64>())
        || address
            .checked_add(count * std::mem::size_of::<i64>())
            .is_none()
    {
        return -1;
    }

    // Bounds, alignment and address arithmetic are checked above; the caller
    // guarantees the allocation's lifetime, initialization and readable extent.
    let cells = unsafe { std::slice::from_raw_parts(ptr, count) };
    let mut total = prior;
    for &cell in cells {
        if !(0..=COST_LIMIT).contains(&cell) || cell > COST_LIMIT - total {
            return -1;
        }
        total += cell;
    }
    total
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_rates_and_threshold() {
        assert_eq!(cost(1, 0, 0, 0, 0, 0), 0);
        assert_eq!(cost(1, 272_000, 0, 0, 0, 0), 5_440_000);
        assert_eq!(cost(1, 272_001, 0, 0, 0, 0), 10_880_040);
        assert_eq!(cost(1, 272_001, 1, 1, 1, 0), 10_880_162);
        assert_eq!(cost(1, 100, 20, 10, 30, 0), 2_770);
        assert_eq!(cost(2, 100, 20, 10, 30, 10), 5_840);
        assert_eq!(cost(2, 10, 0, 0, 10, 10), 800);
        assert_eq!(cost(2, 10, 10, 0, 0, 0), 20);
    }

    #[test]
    fn count_boundaries() {
        assert_eq!(
            cost(2, MAX_COUNT, MAX_COUNT, MAX_COUNT, 0, 0),
            202_000_000_000
        );
        assert_eq!(
            cost(2, MAX_COUNT, 0, MAX_COUNT, MAX_COUNT, MAX_COUNT),
            280_000_000_000
        );
        for index in 0..5 {
            for invalid in [-1, MAX_COUNT + 1, i64::MIN, i64::MAX] {
                let mut counts = [0; 5];
                counts[index] = invalid;
                assert_eq!(
                    cost(2, counts[0], counts[1], counts[2], counts[3], counts[4]),
                    -1
                );
            }
        }
    }

    #[test]
    fn rejects_inconsistent_counts_and_models() {
        assert_eq!(cost(2, 10, 6, 0, 5, 0), -1);
        assert_eq!(cost(2, 10, 0, 0, 5, 6), -1);
        assert_eq!(cost(1, 10, 0, 0, 1, 1), -1);
        for model in [i64::MIN, -1, 0, 3, i64::MAX] {
            assert_eq!(cost(model, 0, 0, 0, 0, 0), -1);
        }
    }

    #[test]
    fn cost_sum_exact_cap_and_overflow() {
        for (prior, cells, expected) in [
            (0, &[0][..], 0),
            (10, &[20, 30][..], 60),
            (0, &[COST_LIMIT][..], COST_LIMIT),
            (1, &[COST_LIMIT - 1][..], COST_LIMIT),
            (COST_LIMIT, &[0][..], COST_LIMIT),
            (1, &[COST_LIMIT][..], -1),
            (0, &[COST_LIMIT, 1][..], -1),
        ] {
            // Each slice supplies a live, initialized allocation for the call.
            assert_eq!(
                unsafe { ccc_cost_sum(prior, cells.len() as i64, cells.as_ptr()) },
                expected
            );
        }
        let zeros = [0; 256];
        let large = [COST_LIMIT; 256];
        assert_eq!(unsafe { ccc_cost_sum(0, 256, zeros.as_ptr()) }, 0);
        assert_eq!(
            unsafe { ccc_cost_sum(COST_LIMIT, 256, zeros.as_ptr()) },
            COST_LIMIT
        );
        assert_eq!(unsafe { ccc_cost_sum(0, 256, large.as_ptr()) }, -1);
    }

    #[test]
    fn cost_sum_rejects_invalid_bounds() {
        let cells = [0];
        for invalid in [i64::MIN, -1, COST_LIMIT + 1, i64::MAX] {
            assert_eq!(unsafe { ccc_cost_sum(invalid, 1, cells.as_ptr()) }, -1);
            let cells = [invalid];
            assert_eq!(unsafe { ccc_cost_sum(0, 1, cells.as_ptr()) }, -1);
        }
        for n in [i64::MIN, -1, 0, 257, i64::MAX] {
            // Invalid lengths are rejected before constructing a slice.
            assert_eq!(unsafe { ccc_cost_sum(0, n, std::ptr::null()) }, -1);
        }
    }

    #[test]
    fn cost_sum_rejects_invalid_pointers() {
        let last_aligned = usize::MAX & !(std::mem::align_of::<i64>() - 1);
        for pointer in [
            std::ptr::null(),
            std::ptr::without_provenance::<i64>(1),
            std::ptr::without_provenance::<i64>(last_aligned),
        ] {
            // Null, misaligned and overflowing addresses fail before any read.
            assert_eq!(unsafe { ccc_cost_sum(0, 1, pointer) }, -1);
        }
    }
}
