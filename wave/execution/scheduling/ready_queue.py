"""Bounded-parallel ready-queue scheduler for small prevalidated DAGs."""
from contextlib import ExitStack
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait

from dispatch_batch import DispatchBatch
from dispatch_signal import Gate, ReviewSignal, gate
import dispatch_rules
from settle_batch import settle_batch

try:
    from native_metrics import call as _native_call
except ImportError:
    _native_call = None

MAX_CONCURRENT = 2
_MAX_NATIVE_LANES = 8
_COLLECT_ACTIONS = 1 | (1 << 2) | (2 << 4)  # 2-bit actions at index 2 * failed + prior
_FALLBACK = object()

def _is_lane(value, n):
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
    if shape is None or type(results) is not dict or type(running_lanes) is not set:
        return None
    n, rows = shape
    done = _lane_mask(results, n)
    busy = _lane_mask(running_lanes, n)
    if done is None or busy is None:
        return None
    lo = rows[0] | (rows[1] << 8) | (rows[2] << 16) | (rows[3] << 24)
    hi = rows[4] | (rows[5] << 8) | (rows[6] << 16) | (rows[7] << 24)
    return n, rows, lo, hi, done, busy

def _mask_is_consistent(mask, n, rows, done, busy, pick=None):
    """Check the complete ready mask and, when supplied, its lowest lane."""
    if type(mask) is not int or mask < 0 or mask >> n:
        return False
    for i in range(n):
        eligible = (not (done >> i) & 1 and not (busy >> i) & 1
                    and rows[i] & ~done == 0)
        if bool((mask >> i) & 1) != eligible:
            return False
    return pick is None or (type(pick) is int and pick == (mask & -mask).bit_length())

def _try_native_call(name, *args):
    try:
        return _native_call(name, *args)
    except Exception:
        return None

def _native_next_ready(deps, results, running_lanes):
    encoded = _encode(deps, results, running_lanes) if _native_call is not None else None
    if encoded is None:
        return _FALLBACK
    n, rows, lo, hi, done, busy = encoded
    packed = _try_native_call("ccc_ready_pick", n, lo, hi, done, busy)
    if type(packed) is not int or packed < 0:
        return _FALLBACK
    mask, lane = packed >> 4, packed & 0xF
    if not _mask_is_consistent(mask, n, rows, done, busy, lane):
        return _FALLBACK
    return lane or None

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

def _native_action(name, expected, *flags):
    """Use a native action only when it matches the independent Python decision."""
    if _native_call is None:
        return expected
    action = _try_native_call(name, *flags)
    return action if type(action) is int and action == expected else expected

def _pair_order(done, running):
    first, second = done
    low, high = running.get(first), running.get(second)
    if not _is_lane(low, _MAX_NATIVE_LANES) or not _is_lane(high, _MAX_NATIVE_LANES) or low == high:
        return None
    if low > high:
        first, second, low, high = second, first, high, low
    packed = _try_native_call("ccc_collect_order", 1 << (low - 1) | 1 << (high - 1))
    return [first, second] if type(packed) is int and packed == (high << 4 | low) else None

def _native_order(done, running):
    """Order a batch of 2..8 distinct lanes natively, or None to fall back."""
    if (_native_call is None or type(done) is not set or type(running) is not dict
            or not 2 <= len(done) <= _MAX_NATIVE_LANES):
        return None
    if len(done) == 2:
        return _pair_order(done, running)
    lanes = [running.get(fut) for fut in done]
    mask = _lane_mask(lanes, _MAX_NATIVE_LANES)
    if mask is None:
        return None
    by_lane = dict(zip(lanes, done))
    if len(by_lane) != len(done):
        return None
    packed = _try_native_call("ccc_collect_order", mask)
    if type(packed) is not int or packed <= 0:
        return None
    order, previous = [], 0
    for _ in lanes:
        lane = packed & 0xF
        if lane <= previous or lane not in by_lane:
            return None
        order.append(by_lane[lane])
        previous, packed = lane, packed >> 4
    return order if packed == 0 else None

def _collect_order(done, running):
    if type(done) is set and len(done) == 1 and type(running) is dict:
        future = next(iter(done))
        if type(future) is Future:
            running[future]  # Preserve the lookup before any future is consumed.
            return [future]
    order = _native_order(done, running)
    return sorted(done, key=lambda f: running[f]) if order is None else order

def _collect(done, running, results, error):
    """Consume a whole completion batch. Return the first observed error."""
    order = _collect_order(done, running)
    rules = _native_action("ccc_collect_actions", _COLLECT_ACTIONS) if len(order) > 1 else None
    for fut in order:
        lane = running.pop(fut)
        exc = fut.exception()
        failed, prior = int(exc is not None), int(error is not None)
        if rules is None:
            expected = 1 if exc is None else 2 if error is None else 0
            action = _native_action("ccc_collect", expected, failed, prior)
        else:
            action = (rules >> (2 * (2 * failed + prior))) & 3
        if action == 1:
            results[lane] = fut.result()
        elif action == 2:
            error = exc
    return error

def run_ready(deps, accepted, worker, cancel, *, capacity=None, slot=None):
    """Run unresolved DAG lanes with at most two in flight; return sorted results.

    Drain workers before raising the first error, cancellation, or a stalled graph.
    """
    if cancel.is_set():
        raise RuntimeError("cancellation already requested")
    with dispatch_rules.scope(_native_call):
        return _run_ready(deps, accepted, worker, cancel, capacity, slot)

def _run_ready(deps, accepted, worker, cancel, capacity, slot):
    results = dict(accepted)
    running = {}
    error, stopped = None, False
    signal = ReviewSignal()
    with ThreadPoolExecutor(max_workers=MAX_CONCURRENT) as pool:
        while True:
            state = Gate.OPEN
            batch = DispatchBatch(_encode, None if _native_call is None else _try_native_call,
                                  _mask_is_consistent, _next_ready)
            with ExitStack() as stack:
                while len(running) < MAX_CONCURRENT:
                    lane = batch.next_lane(deps, results, set(running.values()))
                    if lane is None:
                        break
                    state = gate(running, cancel, capacity, slot, stack)
                    if state is not Gate.OPEN:
                        break
                    inputs = {p: results[p] for p in deps[lane]}
                    running[signal.submit(pool, worker, lane, inputs)] = lane
                stopped = state is Gate.STOP
                if stopped or not running:
                    break
                done = signal.wait_for(wait, running, state is Gate.BLOCKED)
            if done is None:  # Review started: re-check the gate, nothing to collect.
                continue
            error, action = settle_batch(
                done, running, results, error, cancel, _collect,
                None if _native_call is None else _try_native_call, _native_action)
            if action == 2:
                cancel.set()
            if action != 0:
                stopped = True
                break
        while running:
            done, _ = wait(list(running), return_when=FIRST_COMPLETED)
            error, _ = settle_batch(
                done, running, results, error, cancel, _collect,
                None if _native_call is None else _try_native_call, _native_action, after=False)
    has_error = error is not None
    terminal_stopped = not has_error and (stopped or bool(cancel.is_set()))
    unresolved = (not has_error and not terminal_stopped
                  and any(lane not in results for lane in deps))
    expected = 3 if has_error else 2 if terminal_stopped else 1 if unresolved else 0
    action = dispatch_rules.terminal(int(has_error), int(terminal_stopped), int(unresolved))
    if action is None:
        action = _native_action("ccc_end", expected, int(has_error),
                                int(terminal_stopped), int(unresolved))
    if action == 3:
        cancel.set()
        assert cancel.is_set()
        raise error
    if action == 2:
        raise RuntimeError("cancelled")
    if action == 1:
        raise RuntimeError("stalled graph: unresolved lanes with no ready work")
    if cancel.is_set():
        raise RuntimeError("cancelled")
    return [results[i] for i in sorted(deps)]
