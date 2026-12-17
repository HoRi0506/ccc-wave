const MAX_COUNT: i64 = 1_000_000_000_000;
const ROW_WIDTH: usize = 4;

fn valid_count(value: i64) -> bool {
    (0..=MAX_COUNT).contains(&value)
}

/// Sums a selected field, checking only that field's row dependencies.
///
/// # Safety
/// When validation accepts the pointer and length, the caller must provide
/// `n * 4` initialized i64 cells in one live allocation, readable without
/// concurrent mutation for the duration of the call.
pub unsafe fn sum(field: i64, n: i64, ptr: *const i64) -> i64 {
    if !(0..=3).contains(&field) || n <= 0 || ptr.is_null() || !ptr.is_aligned() {
        return -1;
    }
    let Ok(rows) = usize::try_from(n) else {
        return -1;
    };
    let Some(cells) = rows.checked_mul(ROW_WIDTH) else {
        return -1;
    };
    let Some(bytes) = cells.checked_mul(std::mem::size_of::<i64>()) else {
        return -1;
    };
    if bytes > isize::MAX as usize || ptr.addr().checked_add(bytes).is_none() {
        return -1;
    }

    // SAFETY: Alignment, nullness and representable size were checked above;
    // allocation validity and initialized, stable contents are caller obligations.
    let cells = unsafe { std::slice::from_raw_parts(ptr, cells) };
    let mut total = 0;
    for row in cells.chunks_exact(ROW_WIDTH) {
        let value = row[field as usize];
        if !valid_count(value) {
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
        total += value;
    }
    total
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sum_rows(field: i64, rows: &[[i64; 4]]) -> i64 {
        // SAFETY: Each array is a complete row and the slice remains borrowed.
        unsafe { sum(field, rows.len() as i64, rows.as_ptr().cast()) }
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
        }
    }
}
