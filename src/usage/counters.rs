const MAX_COUNT: i64 = 1_000_000_000_000;
const ROW_WIDTH: usize = 4;

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BatchCounts {
    pub input: i64,
    pub output: i64,
    pub cached: i64,
    pub written: i64,
}

fn valid_count(value: i64) -> bool {
    (0..=MAX_COUNT).contains(&value)
}

unsafe fn checked_rows<'a>(n: i64, ptr: *const i64) -> Option<&'a [i64]> {
    if n <= 0 || ptr.is_null() || !ptr.is_aligned() {
        return None;
    }
    let cells = usize::try_from(n).ok()?.checked_mul(ROW_WIDTH)?;
    let bytes = cells.checked_mul(std::mem::size_of::<i64>())?;
    if bytes > isize::MAX as usize || ptr.addr().checked_add(bytes).is_none() {
        return None;
    }

    // SAFETY: Alignment, nullness and representable size were checked above;
    // the caller guarantees a live allocation with initialized, stable contents.
    Some(unsafe { std::slice::from_raw_parts(ptr, cells) })
}

#[inline]
fn accumulate(total: i64, field: usize, row: &[i64]) -> i64 {
    let value = row[field];
    if total < 0 || !valid_count(value) {
        return -1;
    }
    match field {
        2 if valid_count(row[0]) && value > row[0] => return -1,
        3 if !valid_count(row[0])
            || !valid_count(row[2])
            || row[2] > row[0]
            || value > row[0] - row[2] =>
        {
            return -1;
        }
        _ => {}
    }
    if value > MAX_COUNT - total {
        return -1;
    }
    total + value
}

/// Sums a selected field, checking only that field's row dependencies.
///
/// # Safety
/// When validation accepts the pointer and length, the caller must provide
/// `n * 4` initialized i64 cells in one live allocation, readable without
/// concurrent mutation for the duration of the call.
pub unsafe fn sum(field: i64, n: i64, ptr: *const i64) -> i64 {
    if !(0..=3).contains(&field) {
        return -1;
    }
    // SAFETY: The allocation and contents are guaranteed by the caller.
    let Some(cells) = (unsafe { checked_rows(n, ptr) }) else {
        return -1;
    };
    let mut total = 0;
    for row in cells.chunks_exact(ROW_WIDTH) {
        total = accumulate(total, field as usize, row);
        if total < 0 {
            return -1;
        }
    }
    total
}

/// Sums all fields in one scan, marking invalid field totals independently.
/// Rejected pointer/length shapes return four -1 values.
///
/// # Safety
/// When validation accepts the pointer and length, the caller must provide
/// `n * 4` initialized i64 cells in one live allocation, readable without
/// concurrent mutation for the duration of the call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_sum_batch(n: i64, ptr: *const i64) -> BatchCounts {
    let mut totals = [-1; ROW_WIDTH];
    // SAFETY: The allocation and contents are guaranteed by the caller.
    if let Some(cells) = unsafe { checked_rows(n, ptr) } {
        totals = [0; ROW_WIDTH];
        for row in cells.chunks_exact(ROW_WIDTH) {
            if totals[0] >= 0 {
                totals[0] = accumulate(totals[0], 0, row);
            }
            if totals[1] >= 0 {
                totals[1] = accumulate(totals[1], 1, row);
            }
            if totals[2] >= 0 {
                totals[2] = accumulate(totals[2], 2, row);
            }
            if totals[3] >= 0 {
                totals[3] = accumulate(totals[3], 3, row);
            }
            if totals == [-1; ROW_WIDTH] {
                break;
            }
        }
    }
    BatchCounts {
        input: totals[0],
        output: totals[1],
        cached: totals[2],
        written: totals[3],
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sum_rows(field: i64, rows: &[[i64; 4]]) -> i64 {
        // SAFETY: Each array is a complete row and the slice remains borrowed.
        unsafe { sum(field, rows.len() as i64, rows.as_ptr().cast()) }
    }

    fn batch_rows(rows: &[[i64; 4]]) -> [i64; 4] {
        // SAFETY: Each array is a complete row and the slice remains borrowed.
        let result = unsafe { ccc_sum_batch(rows.len() as i64, rows.as_ptr().cast()) };
        [result.input, result.output, result.cached, result.written]
    }

    #[test]
    fn sums_each_field_and_ignores_unrelated_invalid_cells() {
        let rows = [[10, 7, 2, 3], [20, 8, 4, 5]];
        for (field, expected) in [30, 15, 6, 8].into_iter().enumerate() {
            assert_eq!(sum_rows(field as i64, &rows), expected);
        }
        assert_eq!(sum_rows(0, &[[10, -1, -1, -2]]), 10);
        assert_eq!(sum_rows(1, &[[-1, 10, -1, -2]]), 10);
        assert_eq!(sum_rows(2, &[[-1, -1, 10, -2]]), 10);
        assert_eq!(sum_rows(2, &[[MAX_COUNT + 1, -1, 10, -2]]), 10);
        assert_eq!(sum_rows(3, &[[10, -1, 4, 6]]), 6);
    }

    #[test]
    fn rejects_invalid_selected_cells_and_dependencies() {
        for field in 0..4 {
            for invalid in [-2, -1, MAX_COUNT + 1, i64::MAX] {
                let mut row = [MAX_COUNT, 0, 0, 0];
                row[field] = invalid;
                assert_eq!(sum_rows(field as i64, &[row]), -1);
            }
        }
        assert_eq!(sum_rows(2, &[[9, 0, 10, 0]]), -1);
        for row in [[-1, 0, 0, 0], [10, 0, -1, 0], [10, 0, 11, 0], [10, 0, 4, 7]] {
            assert_eq!(sum_rows(3, &[row]), -1);
        }
    }

    #[test]
    fn inclusive_caps_and_aggregate_overflow() {
        for field in 0..4 {
            let mut first = [MAX_COUNT, MAX_COUNT, 0, 0];
            let mut second = [1, 1, 0, 0];
            first[field] = MAX_COUNT - 1;
            second[field] = 1;
            assert_eq!(sum_rows(field as i64, &[first, second]), MAX_COUNT);
            first[field] = MAX_COUNT;
            assert_eq!(sum_rows(field as i64, &[first]), MAX_COUNT);
            assert_eq!(sum_rows(field as i64, &[first, second]), -1);
        }
    }

    #[test]
    fn batch_matches_single_fields() {
        let cases: &[&[[i64; 4]]] = &[
            &[],
            &[[0; 4]],
            &[[10, 7, 2, 3], [20, 8, 4, 5]],
            &[[-1, 8, 3, 0]],
            &[[MAX_COUNT + 1, 0, 10, 0]],
            &[[9, 1, 10, 0]],
            &[[10, -1, 4, 7]],
            &[[10, i64::MAX, -1, 1]],
            &[[i64::MIN, 0, 0, 0]],
            &[[MAX_COUNT, MAX_COUNT, 0, MAX_COUNT], [1, 1, 1, 0]],
            &[[MAX_COUNT, 0, MAX_COUNT, 0], [1, 0, 1, 0]],
            &[[MAX_COUNT, 0, 0, MAX_COUNT], [1, 0, 0, 1]],
            &[
                [MAX_COUNT - 1, MAX_COUNT - 1, 0, MAX_COUNT - 1],
                [1, 1, 0, 1],
            ],
        ];
        for &rows in cases {
            let expected: [i64; 4] = std::array::from_fn(|field| sum_rows(field as i64, rows));
            assert_eq!(batch_rows(rows), expected);
        }
        assert_eq!(batch_rows(&[[-1, -1, 10, -2]]), [-1, -1, 10, -1]);
        assert_eq!(
            batch_rows(&[[MAX_COUNT, MAX_COUNT, 0, MAX_COUNT], [1, 0, 1, 0]]),
            [-1, MAX_COUNT, 1, MAX_COUNT]
        );
    }

    #[test]
    fn batch_matches_scalar_for_large_absent_written_batches() {
        for tail in [[3, 2, 1, -2], [MAX_COUNT, 0, 0, -2], [3, 2, 4, -2]] {
            let rows = [vec![[3, 2, 1, -2]; 16_384], vec![tail]].concat();
            assert_eq!(batch_rows(&rows), [0, 1, 2, 3].map(|f| sum_rows(f, &rows)));
        }
    }

    #[test]
    fn rejects_bad_arguments_before_reading() {
        let row = [0_i64; 4];
        let misaligned = row.as_ptr().cast::<u8>().wrapping_add(1).cast::<i64>();
        let overflowing = (usize::MAX - (std::mem::align_of::<i64>() - 1)) as *const i64;
        // SAFETY: All cases must be rejected before constructing a slice or reading.
        unsafe {
            assert_eq!(sum(0, 1, std::ptr::null()), -1);
            assert_eq!(sum(0, 1, misaligned), -1);
            assert_eq!(sum(0, 1, overflowing), -1);
            assert_eq!(sum(0, i64::MAX, row.as_ptr()), -1);
            for n in [i64::MIN, -1, 0] {
                assert_eq!(sum(0, n, row.as_ptr()), -1);
            }
            for field in [i64::MIN, -1, 4, i64::MAX] {
                assert_eq!(sum(field, 1, row.as_ptr()), -1);
            }
            let invalid = BatchCounts {
                input: -1,
                output: -1,
                cached: -1,
                written: -1,
            };
            for (n, pointer) in [
                (1, std::ptr::null()),
                (1, misaligned),
                (1, overflowing),
                (i64::MAX, row.as_ptr()),
                (i64::MIN, row.as_ptr()),
                (-1, row.as_ptr()),
                (0, row.as_ptr()),
            ] {
                assert_eq!(ccc_sum_batch(n, pointer), invalid);
            }
        }
    }
}
