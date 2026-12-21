"""Validate optional ccc_settle decisions before changing scheduler state."""
from concurrent.futures import Future
from threading import Condition

from batch_effects import settle_effects

_FUTURE_METHODS = tuple((name, getattr(Future, name))
                        for name in ("done", "cancelled", "exception", "result"))


def _snapshot(done, running, results):
    """Observe ordinary finished futures; leave unusual objects to collect."""
    if (type(done) is not set or not 1 <= len(done) <= 2
            or type(running) is not dict or type(results) is not dict):
        return None
    # Exact types come first: foreign keys and lanes are never hashed or compared.
    seen = 0
    for future, lane in running.items():
        if type(future) is not Future or type(lane) is not int or not 1 <= lane <= 8:
            return None
        bit = 1 << lane
        if seen & bit:
            return None
        seen |= bit
    for lane in results:
        if type(lane) is not int or not 1 <= lane <= 8 or seen & (1 << lane):
            return None
    for future in done:
        if type(future) is not Future or future not in running:
            return None
    batch = []
    try:
        for future in done:
            if type(future._condition) is not Condition:
                return None
            for name, method in _FUTURE_METHODS:
                if (name in vars(future)
                        or getattr(getattr(future, name), "__func__", None) is not method):
                    return None
            if not future.done() or future.cancelled():
                return None
            exc = future.exception(timeout=0)
            if exc is not None and not isinstance(exc, BaseException):
                return None
            batch.append((running[future], future, exc))
    except Exception:
        # Probing never replaces collect: its original errors remain observable there.
        return None
    if len(batch) == 2 and batch[0][0] > batch[1][0]:
        batch.reverse()
    return batch


def _decision(batch, error, native_call):
    done_mask = failed_mask = success_mask = order = first = count = 0
    for lane, _, exc in batch:
        bit = 1 << (lane - 1)
        done_mask |= bit
        if exc is None:
            success_mask |= bit
            order |= lane << (4 * count)
            count += 1
        else:
            failed_mask |= bit
            if error is None and first == 0:
                first = lane
    has_error = error is not None or failed_mask != 0
    clear_action, cancelled_action = (2, 2) if has_error else (0, 1)
    try:
        packed = native_call("ccc_settle", done_mask, failed_mask, int(error is not None))
    except Exception:
        # Optional native failures deliberately use the original collect/after path.
        return None
    if type(packed) is not int or not 0 <= packed < (1 << 24):
        return None
    fields = (packed & 255, (packed >> 8) & 255, (packed >> 16) & 15,
              (packed >> 20) & 3, (packed >> 22) & 3)
    if fields != (order, success_mask, first, clear_action, cancelled_action):
        return None
    return first, clear_action, cancelled_action


def settle_batch(done, running, results, error, cancel, collect, native_call,
                 native_action, *, after=True, effects=False):
    """Return (first error, after action); drain mode never consults cancel.

    All packed fields are checked against Python observations before any pop or
    result insertion. Unsupported inputs and native failures retain collect and
    ccc_after, including their mock contracts and exception behavior.
    """
    batch = _snapshot(done, running, results) if native_call is not None else None
    if (effects and batch is not None
            and (error is not None or batch[0][2] is not None
                 or (len(batch) == 2 and batch[1][2] is not None))):
        settled = settle_effects(batch, running, results, error, native_call,
                                 after=after)
        if settled is not None:
            return settled
    decision = _decision(batch, error, native_call) if batch is not None else None
    if decision is not None:
        first, clear_action, cancelled_action = decision
        for lane, future, exc in batch:
            running.pop(future)
            if exc is None:
                results[lane] = future.result()
            elif lane == first:
                error = exc
        if not after:
            return error, 0
        action = clear_action
        if error is None and bool(cancel.is_set()):
            action = cancelled_action
        return error, action
    error = collect(done, running, results, error)
    if not after:
        return error, 0
    has_error = error is not None
    cancelled = False if has_error else bool(cancel.is_set())
    expected = 2 if has_error else 1 if cancelled else 0
    action = native_action("ccc_after", expected, int(has_error), int(cancelled))
    return error, action
