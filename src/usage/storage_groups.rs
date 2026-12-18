use super::LIMIT;

/// Aggregate n triples of (category index, logical size, allocated size).
/// Requires 1 <= groups <= n <= 256, with every category in 0..groups present.
/// Each size and each category's size sums must be in 0..=LIMIT.
/// On success, return 1 and replace the first groups triples with
/// (file count, logical sum, allocated sum), ordered by category index.
/// Remaining triples are unchanged. On any invalid input, return 0 without
/// changing any cells. Access is synchronous; no pointer is retained.
///
/// # Safety
/// If n and groups satisfy the bounds and ptr passes null, alignment, and
/// address checks, ptr must reference n * 3 initialized i64 cells in one live
/// allocation. That allocation must remain exclusively accessible for reading
/// and writing throughout this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_storage_groups(n: i64, groups: i64, ptr: *mut i64) -> i64 {
    if !(1..=256).contains(&n) || !(1..=n).contains(&groups) || ptr.is_null() || !ptr.is_aligned() {
        return 0;
    }
    let cells = n as usize * 3;
    let bytes = cells * size_of::<i64>();
    if bytes > isize::MAX as usize || ptr.addr().checked_add(bytes).is_none() {
        return 0;
    }
    // SAFETY: Bounds and pointer geometry were checked above. The caller
    // supplies initialized memory and exclusive access for this call.
    let rows = unsafe { std::slice::from_raw_parts_mut(ptr, cells) };
    let mut totals = [[0_i64; 3]; 256];
    for row in rows.chunks_exact(3) {
        if !(0..groups).contains(&row[0]) {
            return 0;
        }
        let total = &mut totals[row[0] as usize];
        total[0] += 1;
        for (&size, sum) in row[1..].iter().zip(&mut total[1..]) {
            if !(0..=LIMIT).contains(&size) {
                return 0;
            }
            let Some(value) = sum.checked_add(size).filter(|&v| v <= LIMIT) else {
                return 0;
            };
            *sum = value;
        }
    }
    let totals = &totals[..groups as usize];
    if totals.iter().any(|total| total[0] == 0) {
        return 0;
    }
    // Commit only after all rows, sums, and required categories are valid.
    for (row, total) in rows.chunks_exact_mut(3).zip(totals) {
        row.copy_from_slice(total);
    }
    1
}

#[cfg(test)]
mod tests {
    use super::*;

    fn aggregate(rows: &mut [[i64; 3]], groups: i64) -> i64 {
        // SAFETY: Rows are initialized, contiguous, and exclusively borrowed.
        unsafe { ccc_storage_groups(rows.len() as i64, groups, rows.as_mut_ptr().cast()) }
    }

    fn assert_invalid<const N: usize>(mut rows: [[i64; 3]; N], groups: i64) {
        let original = rows;
        assert_eq!(aggregate(&mut rows, groups), 0);
        assert_eq!(rows, original);
    }

    #[test]
    fn aggregates_interleaved_duplicates_and_preserves_tail() {
        let mut rows = [
            [2, 0, 0],
            [0, 4, 1],
            [1, 0, 0],
            [0, 6, 8],
            [2, 7, 0],
            [1, 0, 3],
        ];
        let original = rows;
        assert_eq!(aggregate(&mut rows, 3), 1);
        assert_eq!(&rows[..3], &[[2, 10, 9], [2, 0, 3], [2, 7, 0]]);
        assert_eq!(&rows[3..], &original[3..]);
    }

    #[test]
    fn accepts_grouped_rows_and_exact_size_limits() {
        let mut rows = [[0, LIMIT - 1, 2], [0, 1, LIMIT - 2], [1, 0, 0]];
        assert_eq!(aggregate(&mut rows, 2), 1);
        assert_eq!(rows, [[2, LIMIT, LIMIT], [1, 0, 0], [1, 0, 0]]);
        let mut single = [[0, LIMIT, LIMIT]];
        assert_eq!(aggregate(&mut single, 1), 1);
        assert_eq!(single, [[1, LIMIT, LIMIT]]);
    }

    #[test]
    fn accepts_maximum_rows_and_categories() {
        let mut rows: [[i64; 3]; 256] =
            std::array::from_fn(|index| [255 - index as i64, LIMIT, LIMIT]);
        assert_eq!(aggregate(&mut rows, 256), 1);
        assert_eq!(rows, [[1, LIMIT, LIMIT]; 256]);
        let mut zeros = [[0; 3]; 256];
        assert_eq!(aggregate(&mut zeros, 1), 1);
        assert_eq!(zeros[0], [256, 0, 0]);
        assert_eq!(&zeros[1..], &[[0; 3]; 255]);
    }

    #[test]
    fn rejects_missing_categories_and_invalid_indices_atomically() {
        assert_invalid([[0, 1, 2], [0, 3, 4], [2, 5, 6]], 3);
        assert_invalid([[1, 1, 2], [1, 3, 4]], 2);
        for index in [i64::MIN, -1, 2, i64::MAX] {
            assert_invalid([[0, 1, 2], [1, 3, 4], [index, 5, 6]], 2);
        }
    }

    #[test]
    fn rejects_late_bad_sizes_and_sum_overflow_atomically() {
        for sizes in [
            [-1, 0],
            [0, -1],
            [i64::MIN, 0],
            [0, i64::MIN],
            [LIMIT + 1, 0],
            [0, LIMIT + 1],
            [i64::MAX, 0],
            [0, i64::MAX],
        ] {
            assert_invalid([[0, 1, 2], [1, 3, 4], [0, sizes[0], sizes[1]]], 2);
        }
        assert_invalid([[0, LIMIT, 0], [1, 0, 0], [0, 1, 0]], 2);
        assert_invalid([[0, 0, LIMIT], [1, 0, 0], [0, 0, 1]], 2);
        assert_invalid([[0, LIMIT, LIMIT], [0, 0, 0], [0, 1, 1]], 1);
    }

    #[test]
    fn rejects_invalid_bounds_before_reading() {
        let mut row = [0_i64; 3];
        let ptr = row.as_mut_ptr();
        for (n, groups) in [
            (i64::MIN, 1),
            (-1, 1),
            (0, 1),
            (257, 1),
            (i64::MAX, 1),
            (1, i64::MIN),
            (1, -1),
            (1, 0),
            (1, 2),
            (2, 3),
            (256, 257),
            (1, i64::MAX),
        ] {
            // SAFETY: Invalid bounds are rejected before accessing memory.
            assert_eq!(unsafe { ccc_storage_groups(n, groups, ptr) }, 0);
            assert_eq!(row, [0; 3]);
        }
    }

    #[test]
    fn rejects_invalid_pointer_geometry_before_reading() {
        let mut row = [0_i64; 3];
        let misaligned = row.as_mut_ptr().cast::<u8>().wrapping_add(1).cast();
        let overflowing =
            std::ptr::without_provenance_mut::<i64>(usize::MAX & !(align_of::<i64>() - 1));
        for ptr in [std::ptr::null_mut(), misaligned, overflowing] {
            // SAFETY: These pointers fail geometry checks before dereferencing.
            assert_eq!(unsafe { ccc_storage_groups(1, 1, ptr) }, 0);
            assert_eq!(row, [0; 3]);
        }
    }
}
