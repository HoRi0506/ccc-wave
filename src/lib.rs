mod child_exit;
mod counters;
mod dashboard;
mod discovery;
mod execution;
mod handoff;
mod planning;
mod pricing;
mod recovery;
mod status;

#[unsafe(no_mangle)]
pub extern "C" fn ccc_version() -> i64 {
    1
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_child_grace(
    linux_or_mac: i64,
    had_leaders: i64,
    remaining: i64,
    index: i64,
) -> i64 {
    child_exit::grace(linux_or_mac, had_leaders, remaining, index)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_cost(
    model: i64,
    total: i64,
    cached: i64,
    output: i64,
    write: i64,
    hour: i64,
) -> i64 {
    pricing::cost(model, total, cached, output, write, hour)
}

/// Sums one field of contiguous four-cell rows.
///
/// # Safety
/// If argument validation accepts the pointer and length, `ptr` must reference
/// `n * 4` initialized i64 cells in one live allocation. That memory must remain
/// readable and must not be mutated for the duration of this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_sum(field: i64, n: i64, ptr: *const i64) -> i64 {
    // SAFETY: The caller supplies the readable allocation described above.
    unsafe { counters::sum(field, n, ptr) }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_cache(input: i64, cached: i64, written: i64) -> i64 {
    status::cache(input, cached, written)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_state(mask: i64) -> i64 {
    status::state(mask)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exported_abi_delegates() {
        assert_eq!(ccc_version(), 1);
        assert_eq!(ccc_child_grace(1, 1, 1, 0), 10);
        assert_eq!(ccc_cost(1, 1, 0, 0, 0, 0), 20);
        assert_eq!(ccc_cache(1, 0, -2), 2);
        assert_eq!(ccc_state(7), 4);
        let row = [1, 2, 0, 0];
        // SAFETY: The array contains one complete initialized row.
        assert_eq!(unsafe { ccc_sum(1, 1, row.as_ptr()) }, 2);
    }
}
