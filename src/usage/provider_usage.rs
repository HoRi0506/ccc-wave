use super::LIMIT;
use crate::counters::BatchCounts;

fn result(values: [i64; 4]) -> BatchCounts {
    BatchCounts {
        input: values[0],
        output: values[2],
        cached: values[1],
        written: values[3],
    }
}

/// Validate and sum 1..=256 rows of [input, cached, output, write].
/// Each field must be in 0..=LIMIT, except write may be -1 for unknown.
/// Cached plus known write must not exceed input in any row.
/// All field sums, including known writes when other writes are unknown,
/// must stay within LIMIT. Any invalid argument or total returns four -1s.
/// Otherwise written is -1 if any write is unknown, and all other fields
/// contain their sums. The pointer is borrowed synchronously and never retained.
///
/// # Safety
/// If n is in 1..=256 and ptr passes null, alignment, and address checks,
/// ptr must reference n * 4 initialized i64 cells in one live allocation.
/// That allocation must remain readable and unmodified throughout this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_provider_usage(n: i64, ptr: *const i64) -> BatchCounts {
    let invalid = result([-1; 4]);
    if !(1..=256).contains(&n) || ptr.is_null() || !ptr.is_aligned() {
        return invalid;
    }
    let cells = n as usize * 4;
    let bytes = cells * size_of::<i64>();
    if bytes > isize::MAX as usize || ptr.addr().checked_add(bytes).is_none() {
        return invalid;
    }
    // SAFETY: Geometry is checked above. The caller guarantees initialized,
    // readable storage in one allocation, unchanged throughout this call.
    let rows = unsafe { std::slice::from_raw_parts(ptr, cells) };
    let mut totals = [0_i64; 4];
    let mut unknown_write = false;
    for row in rows.chunks_exact(4) {
        let (input, cached, output, written) = (row[0], row[1], row[2], row[3]);
        if !(0..=LIMIT).contains(&input)
            || !(0..=LIMIT).contains(&cached)
            || !(0..=LIMIT).contains(&output)
            || !(-1..=LIMIT).contains(&written)
            || cached > input
            || (written >= 0 && written > input - cached)
        {
            return invalid;
        }
        for (field, &value) in row.iter().enumerate() {
            if field == 3 && value == -1 {
                unknown_write = true;
                continue;
            }
            let Some(total) = totals[field].checked_add(value).filter(|&v| v <= LIMIT) else {
                return invalid;
            };
            totals[field] = total;
        }
    }
    if unknown_write {
        totals[3] = -1;
    }
    result(totals)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fields(counts: BatchCounts) -> [i64; 4] {
        [counts.input, counts.output, counts.cached, counts.written]
    }

    fn sum(rows: &[[i64; 4]]) -> [i64; 4] {
        // SAFETY: Rows are initialized, contiguous, and borrowed for this call.
        fields(unsafe { ccc_provider_usage(rows.len() as i64, rows.as_ptr().cast()) })
    }

    #[test]
    fn preserves_declared_field_order() {
        assert_eq!(sum(&[[13, 4, 7, 5]]), [13, 7, 4, 5]);
        assert_eq!(sum(&[[13, 4, 7, 5], [17, 3, 11, 8]]), [30, 18, 7, 13]);
        assert_eq!(size_of::<BatchCounts>(), 4 * size_of::<i64>());
    }

    #[test]
    fn distinguishes_unknown_writes_from_zero() {
        assert_eq!(sum(&[[0, 0, 0, 0]]), [0; 4]);
        assert_eq!(sum(&[[0, 0, 0, -1]]), [0, 0, 0, -1]);
        assert_eq!(sum(&[[12, 2, 3, -1], [11, 1, 4, 6]]), [23, 7, 3, -1]);
        assert_eq!(sum(&[[11, 1, 4, 6], [12, 2, 3, -1]]), [23, 7, 3, -1]);
        assert_eq!(sum(&[[9, 2, 6, 0], [0, 0, 0, -1]]), [9, 6, 2, -1]);
    }

    #[test]
    fn accepts_limits_and_capacity() {
        assert_eq!(sum(&[[LIMIT, 0, LIMIT, LIMIT]]), [LIMIT, LIMIT, 0, LIMIT]);
        assert_eq!(sum(&[[LIMIT, LIMIT, 0, 0]]), [LIMIT, 0, LIMIT, 0]);
        assert_eq!(sum(&[[LIMIT, LIMIT, LIMIT, -1]]), [LIMIT, LIMIT, LIMIT, -1]);
        assert_eq!(
            sum(&[[LIMIT - 2, LIMIT - 3, LIMIT - 1, 1], [2, 1, 1, 1]]),
            [LIMIT, LIMIT, LIMIT - 2, 2]
        );
        assert_eq!(sum(&[[0; 4]; 256]), [0; 4]);
    }

    #[test]
    fn rejects_invalid_fields_and_cache_write_relations() {
        for row in [
            [-1, 0, 0, 0],
            [0, -1, 0, 0],
            [0, 0, -1, 0],
            [0, 0, 0, -2],
            [LIMIT + 1, 0, 0, 0],
            [LIMIT, LIMIT + 1, 0, -1],
            [0, 0, LIMIT + 1, 0],
            [LIMIT, 0, 0, LIMIT + 1],
            [3, 4, 0, -1],
            [3, 2, 1, 2],
            [i64::MIN, 0, 0, -1],
            [0, 0, i64::MAX, 0],
        ] {
            assert_eq!(sum(&[row]), [-1; 4]);
            assert_eq!(sum(&[[5, 1, 2, 3], row]), [-1; 4]);
        }
        let mut rows = [[0; 4]; 256];
        rows[255] = [3, 2, 1, 2];
        assert_eq!(sum(&rows), [-1; 4]);
    }

    #[test]
    fn rejects_overflow_including_known_writes_with_unknowns() {
        for rows in [
            [[LIMIT, 0, 0, 0], [1, 0, 0, 0]],
            [[0, 0, LIMIT, 0], [0, 0, 1, 0]],
            [[LIMIT, LIMIT, 0, 0], [1, 1, 0, 0]],
            [[LIMIT, 0, 0, LIMIT], [1, 0, 0, 1]],
        ] {
            assert_eq!(sum(&rows), [-1; 4]);
        }
        assert_eq!(
            sum(&[[0, 0, 0, -1], [LIMIT, 0, 0, LIMIT], [1, 0, 0, 1]]),
            [-1; 4]
        );
        assert_eq!(
            sum(&[[LIMIT, 0, 0, LIMIT], [1, 0, 0, 1], [0, 0, 0, -1]]),
            [-1; 4]
        );
    }

    #[test]
    fn rejects_invalid_geometry_before_dereferencing() {
        let row = [0_i64; 4];
        let ptr = row.as_ptr();
        for n in [i64::MIN, -1, 0, 257, i64::MAX] {
            // SAFETY: Invalid counts are rejected before memory access.
            assert_eq!(fields(unsafe { ccc_provider_usage(n, ptr) }), [-1; 4]);
        }
        let misaligned = ptr.cast::<u8>().wrapping_add(1).cast::<i64>();
        let overflowing =
            std::ptr::without_provenance::<i64>(usize::MAX & !(align_of::<i64>() - 1));
        for invalid in [std::ptr::null(), misaligned, overflowing] {
            // SAFETY: These pointers fail geometry checks before dereferencing.
            assert_eq!(fields(unsafe { ccc_provider_usage(1, invalid) }), [-1; 4]);
        }
    }
}
