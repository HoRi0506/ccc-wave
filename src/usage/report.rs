#[path = "cache_triples.rs"]
mod cache_triples;
#[path = "provider_usage.rs"]
mod provider_usage;
#[path = "storage_groups.rs"]
mod storage_groups;

const LIMIT: i64 = 1_000_000_000_000;

/// Report totals in codex input/cache, claude input/cache order.
#[repr(C)]
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct ReportPairs {
    pub codex_input: i64,
    pub codex_cached: i64,
    pub claude_input: i64,
    pub claude_cached: i64,
}

fn result(values: [i64; 4]) -> ReportPairs {
    ReportPairs {
        codex_input: values[0],
        codex_cached: values[1],
        claude_input: values[2],
        claude_cached: values[3],
    }
}

/// Sum up to 256 rows of [codex input, cached, claude input, cached].
/// A pair of (-1, -1) is absent; a provider with no present slots stays absent.
/// Invalid arguments, slots, or totals above LIMIT return four -1 values.
/// The borrowed memory is read synchronously and its pointer is never retained.
///
/// # Safety
/// If n is in 1..=256 and ptr passes null, alignment, and address checks,
/// ptr must reference n * 4 initialized i64 cells in one live allocation.
/// That allocation must remain readable and unmodified throughout this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_report_pairs(n: i64, ptr: *const i64) -> ReportPairs {
    let invalid = result([-1; 4]);
    if !(1..=256).contains(&n) || ptr.is_null() || !ptr.is_aligned() {
        return invalid;
    }
    let cells = n as usize * 4;
    let bytes = cells * size_of::<i64>();
    if bytes > isize::MAX as usize || ptr.addr().checked_add(bytes).is_none() {
        return invalid;
    }
    // SAFETY: Checks above reject invalid slice geometry. The caller supplies
    // the initialized, readable allocation and keeps it unchanged during use.
    let rows = unsafe { std::slice::from_raw_parts(ptr, cells) };
    let mut totals = [0_i64; 4];
    let mut present = [false; 2];
    for row in rows.chunks_exact(4) {
        for (provider, seen) in present.iter_mut().enumerate() {
            let offset = provider * 2;
            let (input, cached) = (row[offset], row[offset + 1]);
            if input == -1 && cached == -1 {
                continue;
            }
            if !(0..=LIMIT).contains(&input) || !(0..=input).contains(&cached) {
                return invalid;
            }
            let Some(input_sum) = totals[offset].checked_add(input).filter(|&v| v <= LIMIT) else {
                return invalid;
            };
            let Some(cached_sum) = totals[offset + 1]
                .checked_add(cached)
                .filter(|&v| v <= LIMIT)
            else {
                return invalid;
            };
            totals[offset] = input_sum;
            totals[offset + 1] = cached_sum;
            *seen = true;
        }
    }
    for (provider, seen) in present.into_iter().enumerate() {
        if !seen {
            totals[provider * 2] = -1;
            totals[provider * 2 + 1] = -1;
        }
    }
    result(totals)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sum(rows: &[[i64; 4]]) -> ReportPairs {
        // SAFETY: Rows are initialized, contiguous, and borrowed for this call.
        unsafe { ccc_report_pairs(rows.len() as i64, rows.as_ptr().cast()) }
    }

    #[test]
    fn preserves_presence_and_provider_order() {
        assert_eq!(sum(&[[-1; 4]]), result([-1; 4]));
        assert_eq!(sum(&[[0, 0, -1, -1]]), result([0, 0, -1, -1]));
        assert_eq!(sum(&[[-1, -1, 0, 0]]), result([-1, -1, 0, 0]));
        assert_eq!(
            sum(&[[8, 3, -1, -1], [-1, -1, 9, 4], [2, 1, 0, 0]]),
            result([10, 4, 9, 4])
        );
        assert_eq!(
            sum(&[[LIMIT, LIMIT, LIMIT, 0]]),
            result([LIMIT, LIMIT, LIMIT, 0])
        );
        assert_eq!(size_of::<ReportPairs>(), 4 * size_of::<i64>());
    }

    #[test]
    fn rejects_invalid_slots_and_totals_as_a_whole() {
        for pair in [
            [-1, 0],
            [0, -1],
            [-2, -2],
            [1, 2],
            [LIMIT + 1, 0],
            [i64::MAX, 0],
        ] {
            assert_eq!(sum(&[[pair[0], pair[1], 5, 2]]), result([-1; 4]));
            assert_eq!(sum(&[[5, 2, pair[0], pair[1]]]), result([-1; 4]));
        }
        assert_eq!(sum(&[[LIMIT, 0, 1, 1], [1, 0, 1, 1]]), result([-1; 4]));
        assert_eq!(sum(&[[1, 1, LIMIT, LIMIT], [1, 1, 1, 1]]), result([-1; 4]));
    }

    #[test]
    fn accepts_capacity_and_rejects_invalid_geometry_before_reading() {
        let rows = [[0_i64; 4]; 256];
        assert_eq!(sum(&rows), result([0; 4]));
        let ptr = rows.as_ptr().cast::<i64>();
        for n in [i64::MIN, -1, 0, 257, i64::MAX] {
            // SAFETY: Invalid counts are rejected before any memory access.
            assert_eq!(unsafe { ccc_report_pairs(n, ptr) }, result([-1; 4]));
        }
        let misaligned = ptr.cast::<u8>().wrapping_add(1).cast::<i64>();
        let overflowing =
            std::ptr::without_provenance::<i64>(usize::MAX & !(align_of::<i64>() - 1));
        for invalid in [std::ptr::null(), misaligned, overflowing] {
            // SAFETY: These pointers fail geometry checks before dereferencing.
            assert_eq!(unsafe { ccc_report_pairs(1, invalid) }, result([-1; 4]));
        }
    }
}
