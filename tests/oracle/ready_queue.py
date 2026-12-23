"""Bounded-parallel ready-queue scheduler for small prevalidated DAGs."""
from contextlib import ExitStack
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait

from dispatch_batch import DispatchBatch, _verify_ready
from dispatch_signal import Gate, ReviewSignal, gate
import dispatch_rules
from lane_encoding import (  # Re-exported: callers import and patch these names here.
    _MAX_NATIVE_LANES, _dependency_rows, _encode, _is_lane, _lane_mask)
from settle_batch import settle_batch

try:
    from native_metrics import call as _native_call
except ImportError:
    _native_call = None

MAX_CONCURRENT = 2
_COLLECT_ACTIONS = 1 | (1 << 2) | (2 << 4)  # 2-bit actions at index 2 * failed + prior
_QUEUE_CYCLE = 0xD9C0  # Finish, wait, blocked wait, or stop, indexed by gate and running.
_QUEUE_GATES = (Gate.OPEN, Gate.BLOCKED, Gate.COLLECT, Gate.STOP)
_FALLBACK = object()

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
    # Verify against the fields sent, even if encoded changed during the call.
    sent = (n, rows, lo, hi, done, busy)
    if _verify_ready(packed, 1, sent, _mask_is_consistent) is None:
        return _FALLBACK
    return (packed & 0xF) or None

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

def _native_order(done, running):
    """Order a batch of 2..8 distinct lanes natively, or None to fall back."""
    if (_native_call is None or type(done) is not set or type(running) is not dict
            or not 2 <= len(done) <= _MAX_NATIVE_LANES):
        return None
    # Lookups may hash foreign objects that mutate done. A pair is unpacked before
    # any lookup; larger batches iterate live, so a size change still raises.
    futures = tuple(done) if len(done) == 2 else done
    lanes = [running.get(fut) for fut in futures]
    mask = _lane_mask(lanes, _MAX_NATIVE_LANES)
    # A same-size mutation can make live iteration yield more lanes than futures,
    # so prove the lanes distinct and then complete before the native call.
    if mask is None or bin(mask).count("1") != len(lanes):
        return None
    by_lane = dict(zip(lanes, futures))
    if len(by_lane) != len(futures):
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

class _Slots(ExitStack):
    """Retain granted permits across batches without reacquiring our own lock."""
    def __init__(self):
        super().__init__()
        self.count = 0

    def enter_context(self, context):
        granted = super().enter_context(context)
        if granted:
            self.count += 1
        return granted

    def close(self):
        try:
            super().close()
        finally:
            self.count = 0

def run_ready(deps, accepted, worker, cancel, *, capacity=None, slot=None,
              limit=MAX_CONCURRENT):
    """Run unresolved DAG lanes with two workers, or three explicitly budgeted.

    Drain workers before raising the first error, cancellation, or a stalled graph.
    """
    if type(limit) is not int or limit not in (2, 3):
        raise ValueError('parallel limit must be 2 or 3')
    if limit == 3:
        from session_capacity import extra_slot, parallel_limit
        if slot is not extra_slot or parallel_limit() != 3:
            limit = MAX_CONCURRENT
    if cancel.is_set():
        raise RuntimeError("cancellation already requested")
    with dispatch_rules.scope(_native_call):
        return _run_ready(deps, accepted, worker, cancel, capacity, slot, limit)

def _run_ready(deps, accepted, worker, cancel, capacity, slot, limit=MAX_CONCURRENT):
    from dispatch_batch import NextBatch
    results = dict(accepted)
    running = {}
    cycle = _native_action("ccc_queue_cycle", _QUEUE_CYCLE)
    native = None if _native_call is None else _try_native_call
    if native is not None and dispatch_rules.state(0, 0, 0) == 0:
        native = NextBatch(native, _encode, _mask_is_consistent, deps, results, running)
    error, stopped = None, False
    signal = ReviewSignal()
    with ThreadPoolExecutor(max_workers=limit) as pool, _Slots() as stack:
        while True:
            if len(running) <= 1:
                stack.close()
            state = Gate.OPEN
            batch = DispatchBatch(_encode, native,
                                  _mask_is_consistent, _next_ready)
            while len(running) < limit:
                lane = batch.next_lane(deps, results, set(running.values()))
                if lane is None:
                    break
                state = gate(running, cancel, capacity, slot, stack)
                if state is not Gate.OPEN:
                    break
                inputs = {p: results[p] for p in deps[lane]}
                running[signal.submit(pool, worker, lane, inputs)] = lane
            index = _QUEUE_GATES.index(state) + 4 * bool(running)
            action = (cycle >> (2 * index)) & 3
            stopped = action == 3
            if action in (0, 3):
                break
            done = signal.wait_for(wait, running, action == 2)
            if done is None:  # Review started: re-check the gate, nothing to collect.
                continue
            error, action = settle_batch(
                done, running, results, error, cancel, _collect,
                native, _native_action, effects=True)
            if action == 2:
                cancel.set()
            if action != 0:
                stopped = True
                break
        while running:
            if len(running) <= 1:
                stack.close()
            done, _ = wait(list(running), return_when=FIRST_COMPLETED)
            error, _ = settle_batch(
                done, running, results, error, cancel, _collect,
                None if _native_call is None else _try_native_call, _native_action,
                after=False, effects=True)
    has_error = error is not None
    terminal_stopped = not has_error and (stopped or bool(cancel.is_set()))
    unresolved = (not has_error and not terminal_stopped
                  and any(lane not in results for lane in deps))
    flags = (int(has_error), int(terminal_stopped), int(unresolved))
    action = dispatch_rules.terminal(*flags)
    if action is None:
        expected = dispatch_rules.decode_terminal(dispatch_rules._EXPECTED, *flags)
        action = _native_action("ccc_end", expected, *flags)
    if action == 3:
        cancel.set()
        assert cancel.is_set()
        raise error
    if action == 1:
        raise RuntimeError("stalled graph: unresolved lanes with no ready work")
    if action == 2 or cancel.is_set():
        raise RuntimeError("cancelled")
    return [results[i] for i in sorted(deps)]
