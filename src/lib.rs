#[path = "monitor/child_exit.rs"]
mod child_exit;
#[path = "usage/claude_cache.rs"]
mod claude_cache;
#[path = "usage/counters.rs"]
mod counters;
#[path = "dashboard/dashboard.rs"]
mod dashboard;
#[path = "monitor/directory_watch.rs"]
mod directory_watch;
#[path = "workflow/discovery.rs"]
mod discovery;
#[path = "workflow/execution.rs"]
mod execution;
#[path = "monitor/exit_registration.rs"]
mod exit_registration;
#[path = "monitor/exit_wait.rs"]
mod exit_wait;
#[path = "usage/fork_delta.rs"]
mod fork_delta;
#[cfg(unix)]
#[path = "monitor/group_probe.rs"]
mod group_probe;
#[path = "dashboard/handoff.rs"]
mod handoff;
#[path = "monitor/inotify.rs"]
mod inotify;
#[path = "usage/normalize.rs"]
mod normalize;
#[path = "workflow/planning/planning.rs"]
mod planning;
#[path = "monitor/poll_event.rs"]
mod poll_event;
#[path = "usage/pricing.rs"]
mod pricing;
#[path = "workflow/recovery/recovery.rs"]
mod recovery;
#[path = "usage/report.rs"]
mod report;
#[path = "dashboard/session_listing.rs"]
mod session_listing;
#[path = "setup/setup_checks.rs"]
mod setup_checks;
#[path = "setup/setup_ready.rs"]
mod setup_ready;
#[path = "dashboard/status.rs"]
mod status;
#[path = "dashboard/viewer_busy.rs"]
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

#[unsafe(no_mangle)]
pub extern "C" fn ccc_usage_input(base: i64, read: i64, write: i64) -> i64 {
    normalize::input(base, read, write)
}

/// Return a validated fork delta at index 0/1/2, or -1 for invalid input.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_fork_delta(
    parent_input: i64,
    parent_cached: i64,
    parent_output: i64,
    child_input: i64,
    child_cached: i64,
    child_output: i64,
    index: i64,
) -> i64 {
    fork_delta::delta(
        parent_input,
        parent_cached,
        parent_output,
        child_input,
        child_cached,
        child_output,
        index,
    )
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
mod tests;
