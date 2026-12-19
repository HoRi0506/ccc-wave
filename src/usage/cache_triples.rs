use super::LIMIT;
use crate::counters::BatchCounts;

/// Sum 1..=256 contiguous [input, cached, output] rows.
/// Input includes cached tokens. Every count and field sum must be in
/// 0..=LIMIT, and cached must not exceed input in any row.
/// Invalid arguments, rows, or sums return four -1 values; success sets
/// written to zero. The borrowed pointer is never retained.
///
/// # Safety
/// If n is in 1..=256 and ptr passes null, alignment, and address checks,
/// ptr must reference n * 3 initialized i64 cells in one live allocation.
/// That allocation must remain readable and unmodified throughout this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_cache_triples(n: i64, ptr: *const i64) -> BatchCounts {
    let invalid = BatchCounts {
        input: -1,
        output: -1,
        cached: -1,
        written: -1,
    };
    if !(1..=256).contains(&n) || ptr.is_null() || !ptr.is_aligned() {
        return invalid;
    }
    let cells = n as usize * 3;
    let bytes = cells * std::mem::size_of::<i64>();
    if bytes > isize::MAX as usize || ptr.addr().checked_add(bytes).is_none() {
        return invalid;
    }
    // SAFETY: Geometry was checked above; the caller guarantees initialized,
    // readable memory in one allocation, unchanged for this synchronous call.
    let rows = unsafe { std::slice::from_raw_parts(ptr, cells) };
    let mut totals = [0_i64; 3];
    for row in rows.chunks_exact(3) {
        if !(0..=LIMIT).contains(&row[0])
            || !(0..=row[0]).contains(&row[1])
            || !(0..=LIMIT).contains(&row[2])
        {
            return invalid;
        }
        for (total, value) in totals.iter_mut().zip(row) {
            let Some(sum) = total.checked_add(*value).filter(|&v| v <= LIMIT) else {
                return invalid;
            };
            *total = sum;
        }
    }
    BatchCounts {
        input: totals[0],
        output: totals[2],
        cached: totals[1],
        written: 0,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn values(counts: BatchCounts) -> [i64; 4] {
        [counts.input, counts.output, counts.cached, counts.written]
    }

    fn sum(rows: &[[i64; 3]]) -> [i64; 4] {
        // SAFETY: The initialized rows remain readable and unchanged.
        values(unsafe { ccc_cache_triples(rows.len() as i64, rows.as_ptr().cast()) })
    }

    #[test]
    fn preserves_triple_order_and_accepts_bounds() {
        assert_eq!(sum(&[[7, 2, 11], [3, 1, 4]]), [10, 15, 3, 0]);
        assert_eq!(sum(&[[0, 0, 0]]), [0; 4]);
        assert_eq!(sum(&[[LIMIT, LIMIT, LIMIT]]), [LIMIT, LIMIT, LIMIT, 0]);
        assert_eq!(sum(&[[0; 3]; 256]), [0; 4]);
    }

    #[test]
    fn rejects_invalid_rows_and_field_sum_overflow() {
        for row in [
            [-1, 0, 0],
            [0, -1, 0],
            [0, 0, -1],
            [1, 2, 0],
            [LIMIT + 1, 0, 0],
            [1, 0, LIMIT + 1],
            [i64::MAX, 0, 0],
            [0, 0, i64::MAX],
        ] {
            assert_eq!(sum(&[[5, 2, 3], row]), [-1; 4]);
        }
        assert_eq!(sum(&[[LIMIT, 0, 0], [1, 0, 0]]), [-1; 4]);
        assert_eq!(sum(&[[0, 0, LIMIT], [0, 0, 1]]), [-1; 4]);
        assert_eq!(sum(&[[LIMIT, LIMIT, 0], [1, 1, 0]]), [-1; 4]);
    }

    #[test]
    fn rejects_invalid_geometry_before_reading() {
        let rows = [[0_i64; 3]];
        let ptr = rows.as_ptr().cast::<i64>();
        for n in [i64::MIN, -1, 0, 257, i64::MAX] {
            // SAFETY: Invalid counts are rejected before dereferencing.
            assert_eq!(values(unsafe { ccc_cache_triples(n, ptr) }), [-1; 4]);
        }
        let misaligned = ptr.cast::<u8>().wrapping_add(1).cast::<i64>();
        let overflowing =
            std::ptr::without_provenance::<i64>(usize::MAX & !(std::mem::align_of::<i64>() - 1));
        for invalid in [std::ptr::null(), misaligned, overflowing] {
            // SAFETY: These pointers fail geometry checks before dereferencing.
            assert_eq!(values(unsafe { ccc_cache_triples(1, invalid) }), [-1; 4]);
        }
    }
}
