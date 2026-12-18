mod child_exit;
mod counters;
mod dashboard;
mod directory_watch;
mod discovery;
mod execution;
mod exit_registration;
mod exit_wait;
#[cfg(unix)]
mod group_probe;
mod handoff;
mod inotify;
mod planning;
mod poll_event;
mod pricing;
mod recovery;
mod session_listing;
mod setup_checks;
mod setup_ready;
mod status;
mod viewer_busy;

#[unsafe(no_mangle)]
pub extern "C" fn ccc_version() -> i64 {
    1
}

#[cfg(unix)]
#[unsafe(no_mangle)]
pub extern "C" fn ccc_group_exists(group: i64) -> i64 {
    group_probe::exists(group)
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

/// Register an exit using a borrowed queue or a token-owned Linux pidfd.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_exit_register(queue: i64, pid: i64, token: i64) -> i64 {
    exit_registration::register(queue, pid, token)
}

/// Release only the descriptor owned by this token; repeated release is safe.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_exit_release(token: i64) -> i64 {
    exit_registration::release(token)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_exit_wait(queue: i64, a: i64, b: i64) -> i64 {
    exit_wait::wait(queue, a, b)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_exit_many(
    queue: i64,
    a: i64,
    b: i64,
    c: i64,
    d: i64,
    e: i64,
    f: i64,
    g: i64,
    h: i64,
) -> i64 {
    exit_wait::many(queue, [a, b, c, d, e, f, g, h])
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

/// Initialize Linux inotify (`fd == -1`) or add a directory watch.
/// Returns a nonnegative fd/watch id, -1 before any syscall, or -(errno + 1).
///
/// # Safety
/// When non-null and `byte_len` is in `1..=4096`, `ptr` must reference
/// `byte_len` initialized, readable bytes in one live allocation. The memory
/// must remain readable and must not be mutated for the duration of this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_inotify_watch(ptr: *const u8, byte_len: i64, fd: i64) -> i64 {
    // SAFETY: The caller supplies the readable allocation described above.
    unsafe { directory_watch::watch(ptr, byte_len, fd) }
}

/// Parse inotify bytes: 0 unchanged, 1 removal, 2 empty, 3 truncated header,
/// 4 truncated name, or -1 for a null pointer or length outside 0..=65536.
///
/// # Safety
/// When `ptr` is non-null and `byte_len` is in `1..=65536`, it must reference
/// that many initialized bytes in one live allocation. The memory must remain
/// readable and must not be mutated for the duration of this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_inotify_removed(ptr: *const u8, byte_len: i64) -> i64 {
    // SAFETY: The caller supplies the readable allocation described above.
    unsafe { inotify::removed(ptr, byte_len) }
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

/// Classifies packed session aliases: -1 invalid, 0 unknown, 1 connected,
/// 2 disconnected.
///
/// # Safety
/// If both counts are in `0..=32`, `ptr` is non-null and `byte_len` equals
/// `16 * (1 + connected + disconnected)`, `ptr` must reference `byte_len`
/// initialized bytes in one live allocation. That memory must remain readable
/// and must not be mutated for the duration of this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_session_listing(
    ptr: *const u8,
    byte_len: i64,
    connected: i64,
    disconnected: i64,
) -> i64 {
    // SAFETY: The caller supplies the readable allocation described above.
    unsafe { session_listing::classify(ptr, byte_len, connected, disconnected) }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_setup_checks(
    schema_ok: i64,
    scope_ok: i64,
    calls_zero: i64,
    codex_bits: i64,
    claude_bits: i64,
) -> i64 {
    setup_checks::checks(schema_ok, scope_ok, calls_zero, codex_bits, claude_bits)
}

/// Return zero only when subscriptions, model lookup, and session are ready.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_setup_ready(
    codex_ok: i64,
    claude_ok: i64,
    model_ok: i64,
    session_code: i64,
) -> i64 {
    setup_ready::ready(codex_ok, claude_ok, model_ok, session_code)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_cache(input: i64, cached: i64, written: i64) -> i64 {
    status::cache(input, cached, written)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_state(mask: i64) -> i64 {
    status::state(mask)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_viewer_busy(active: i64, started: i64, terminal: i64) -> i64 {
    viewer_busy::busy(active, started, terminal)
}

/// Classify a poll event: 0 invalid, 1 directory, 2 owner, 3 process.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_poll_event(
    fd: i64,
    mask: i64,
    directory: i64,
    owner: i64,
    known: i64,
) -> i64 {
    poll_event::classify(fd, mask, directory, owner, known)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exported_abi_delegates() {
        assert_eq!(ccc_version(), 1);
        #[cfg(unix)]
        assert_eq!(ccc_group_exists(1), -1);
        assert_eq!(ccc_child_grace(1, 1, 1, 0), 10);
        assert_eq!(ccc_exit_register(-2, 2, 1), -1);
        assert_eq!(ccc_exit_release(0), -1);
        assert_eq!(ccc_exit_wait(-2, -1, -1), -1);
        assert_eq!(ccc_exit_many(-2, 2, 3, 4, -1, -1, -1, -1, -1), -1);
        assert_eq!(ccc_cost(1, 1, 0, 0, 0, 0), 20);
        assert_eq!(ccc_setup_checks(1, 1, 1, 7, 7), 3);
        assert_eq!(ccc_setup_checks(1, 1, 1, 7, 5), 1);
        assert_eq!(ccc_setup_checks(1, 1, 0, 7, 7), 0);
        assert_eq!(ccc_setup_checks(1, 1, 1, 8, 7), -1);
        assert_eq!(ccc_setup_ready(1, 1, 1, 1), 0);
        assert_eq!(ccc_setup_ready(1, 1, 1, 2), 0);
        assert_eq!(ccc_setup_ready(1, 1, 0, 1), 1);
        assert_eq!(ccc_setup_ready(1, 1, 1, 3), 1);
        assert_eq!(ccc_cache(1, 0, -2), 2);
        assert_eq!(ccc_state(7), 4);
        assert_eq!(ccc_viewer_busy(1, 0, 1), 1);
        assert_eq!(ccc_viewer_busy(0, 1, 1), 0);
        assert_eq!(ccc_viewer_busy(1, -1, 0), -1);
        let row = [1, 2, 0, 0];
        // SAFETY: The array contains one complete initialized row.
        assert_eq!(unsafe { ccc_sum(1, 1, row.as_ptr()) }, 2);
        let packed = b"00000000000000010000000000000001";
        // SAFETY: The array holds exactly two packed 16-byte aliases.
        assert_eq!(unsafe { ccc_session_listing(packed.as_ptr(), 32, 1, 0) }, 1);
        // SAFETY: A null pointer is rejected before any read.
        assert_eq!(
            unsafe { ccc_session_listing(std::ptr::null(), 16, 0, 0) },
            -1
        );
    }
}
