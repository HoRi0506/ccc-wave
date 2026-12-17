"""Bounded-parallel ready-queue scheduler for small prevalidated DAGs.

Public API: run_ready(deps, accepted, worker, cancel).
"""
from contextlib import ExitStack
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

try:
    from native_metrics import call as _native_call
except ImportError:
    _native_call = None

MAX_CONCURRENT = 2
_MAX_NATIVE_LANES = 8
_FALLBACK = object()


def _is_lane(value, n):
    """True for an exact int (not bool) lane number in 1..n."""
    return type(value) is int and 1 <= value <= n


def _lane_mask(lanes, n):
    """Pack in-range exact int lanes into a bit mask, or None if unusual."""
    mask = 0
    for lane in lanes:
        if not _is_lane(lane, n):
            return None
        mask |= 1 << (lane - 1)
    return mask


def _dependency_rows(deps):
    """Return (n, rows) for a plain contiguous 1..n deps dict, else None."""
    if type(deps) is not dict:
        return None
    n = len(deps)
    if not 1 <= n <= _MAX_NATIVE_LANES:
        return None
    rows = [0] * _MAX_NATIVE_LANES
    for lane, preds in deps.items():
        if not _is_lane(lane, n) or type(preds) not in (list, tuple):
            return None
        row = _lane_mask(preds, n)
        if row is None:
            return None
        rows[lane - 1] = row
    return n, rows


def _encode(deps, results, running_lanes):
    """Encode scheduler state as exact native ints, or None to fall back."""
    shape = _dependency_rows(deps)
    if shape is None:
        return None
    n, rows = shape
    if type(results) is not dict or type(running_lanes) is not set:
        return None
    done = _lane_mask(results, n)
    busy = _lane_mask(running_lanes, n)
    if done is None or busy is None:
        return None
    lo = sum(rows[i] << (8 * i) for i in range(4))
    hi = sum(rows[4 + i] << (8 * i) for i in range(4))
    return n, rows, lo, hi, done, busy


def _mask_is_consistent(mask, n, rows, done, busy):
    """Postcondition: mask holds exactly the unfinished, idle, unblocked lanes."""
    if type(mask) is not int or mask < 0 or mask >> n:
        return False
    for i in range(n):
        eligible = (not (done >> i) & 1 and not (busy >> i) & 1
                    and rows[i] & ~done == 0)
        if bool((mask >> i) & 1) != eligible:
            return False
    return True


def _native_next_ready(deps, results, running_lanes):
    """Ask the native ready-mask kernel; return a lane, None or _FALLBACK."""
    if _native_call is None:
        return _FALLBACK
    encoded = _encode(deps, results, running_lanes)
    if encoded is None:
        return _FALLBACK
    n, rows, lo, hi, done, busy = encoded
    try:
        mask = _native_call("ccc_ready", n, lo, hi, done, busy)
    except Exception:
        return _FALLBACK
    if not _mask_is_consistent(mask, n, rows, done, busy):
        return _FALLBACK
    if mask == 0:
        return None
    return (mask & -mask).bit_length()


def _next_ready(deps, results, running_lanes):
    """Return the lowest unresolved, not running lane whose predecessors are done."""
    lane = _native_next_ready(deps, results, running_lanes)
    if lane is not _FALLBACK:
        return lane
    for lane in sorted(deps):
        if lane in results or lane in running_lanes:
            continue
        if all(p in results for p in deps[lane]):
            return lane
    return None


def _collect(done, running, results, error):
    """Consume a whole completion batch. Return the first observed error."""
    for fut in sorted(done, key=lambda f: running[f]):
        lane = running.pop(fut)
        exc = fut.exception()
        if exc is None:
            results[lane] = fut.result()
        elif error is None:
            error = exc
    return error


def run_ready(deps, accepted, worker, cancel, *, capacity=None, slot=None):
    """Run unresolved lanes of a DAG with at most two in flight.

    Returns [results[i] for i in sorted(deps)]. Re-raises the first observed
    worker exception after setting cancel and draining running work. Raises
    RuntimeError on preset or observed cancellation, or on a stalled graph.
    """
    if cancel.is_set():
        raise RuntimeError("cancellation already requested")
    results = dict(accepted)
    running = {}
    error = None
    stopped = False
    with ThreadPoolExecutor(max_workers=MAX_CONCURRENT) as pool:
        while True:
            with ExitStack() as stack:
                while len(running) < MAX_CONCURRENT:
                    lane = _next_ready(deps, results, set(running.values()))
                    if lane is None:
                        break
                    if cancel.is_set():
                        stopped = True
                        break
                    # Only gate a second submission. Existing workers always drain.
                    if running and capacity is not None and capacity() == 1:
                        break
                    if running and slot and not stack.enter_context(slot()):
                        break
                    if cancel.is_set():
                        stopped = True
                        break
                    inputs = {p: results[p] for p in deps[lane]}
                    running[pool.submit(worker, lane, inputs)] = lane
                if stopped or not running:
                    break
                done, _ = wait(list(running), return_when=FIRST_COMPLETED)
            error = _collect(done, running, results, error)
            if error is not None:
                cancel.set()
                stopped = True
                break
            if cancel.is_set():
                stopped = True
                break
        while running:
            done, _ = wait(list(running), return_when=FIRST_COMPLETED)
            error = _collect(done, running, results, error)
    if error is not None:
        cancel.set()
        assert cancel.is_set()
        raise error
    if stopped:
        raise RuntimeError("cancelled")
    if cancel.is_set():
        raise RuntimeError("cancelled")
    if any(lane not in results for lane in deps):
        raise RuntimeError("stalled graph: unresolved lanes with no ready work")
    if cancel.is_set():
        raise RuntimeError("cancelled")
    return [results[i] for i in sorted(deps)]
