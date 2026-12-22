"""Validate optional native settlement before changing scheduler state."""
from concurrent.futures import Future
from functools import lru_cache
from threading import Condition

_FUTURE_METHODS = tuple((name, getattr(Future, name))
                        for name in ("done", "cancelled", "exception", "result"))


def _snapshot_details(done, running, results):
    """Observe ordinary finished futures and collect their validated masks."""
    if (type(done) is not set or not 1 <= len(done) <= 2
            or type(running) is not dict or type(results) is not dict):
        return None
    # Exact types come first: foreign keys and lanes are never hashed or compared.
    seen = 0
    for future, lane in running.items():
        if type(future) is not Future or type(lane) is not int or not 1 <= lane <= 8:
            return None
        bit = 1 << (lane - 1)
        if seen & bit:
            return None
        seen |= bit
    for lane in results:
        if type(lane) is not int or not 1 <= lane <= 8 or seen & (1 << (lane - 1)):
            return None
    for future in done:
        if type(future) is not Future or future not in running:
            return None
    batch = []
    done_mask = failed_mask = 0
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
            lane = running[future]
            batch.append((lane, future, exc))
            bit = 1 << (lane - 1)
            done_mask |= bit
            if exc is not None:
                failed_mask |= bit
    except Exception:
        # Probing never replaces collect: its original errors remain observable there.
        return None
    if len(batch) == 2 and batch[0][0] > batch[1][0]:
        batch.reverse()
    return batch, done_mask, failed_mask


def _snapshot(done, running, results):
    """Return the original sorted list of triples, or None for collect inputs."""
    snapshot = _snapshot_details(done, running, results)
    return None if snapshot is None else snapshot[0]


@lru_cache(maxsize=256)
def _certificate(done, failed, prior):
    """Certify all bits for the 256 possible validated snapshot inputs."""
    success = done ^ failed
    low = (success & -success).bit_length()
    high = success.bit_length()
    order = low | ((high << 4) if high != low else 0)
    first = (failed & -failed).bit_length() if prior == 0 else 0
    actions = 0xA00000 if failed or prior else 0x400000
    # Spread completed and failed masks as two independent eight-bit planes.
    planes = done | (failed << 16)
    planes = (planes | (planes << 4)) & 0x0F0F0F0F
    planes = (planes | (planes << 2)) & 0x33333333
    planes = (planes | (planes << 1)) & 0x55555555
    effects = (planes & 0xFFFF) | ((planes >> 16) << 1)
    if first:
        effects &= ~(1 << (2 * (first - 1)))
    return (order | (success << 8) | (first << 16) | actions
            | (effects << 24))


def _decision(done, failed, prior, native_call, effects):
    """Check each native return independently against a pure cached certificate."""
    expected = _certificate(done, failed, prior)
    names = (("ccc_settle_effects", "ccc_settle")
             if effects and (failed or prior) else ("ccc_settle",))
    for name in names:
        try:
            packed = native_call(name, done, failed, prior)
        except Exception:
            # Optional effects failures try scalar settlement, then collect/after.
            continue
        certificate = expected if name == "ccc_settle_effects" else expected & 0xFFFFFF
        if type(packed) is int and packed == certificate:
            return packed
    return None


def settle_batch(done, running, results, error, cancel, collect, native_call,
                 native_action, *, after=True, effects=False):
    """Return (first error, after action); drain mode never consults cancel.

    Every packed bit is certified before mutation. Unsupported inputs and native
    failures retain collect and ccc_after, including their exception behavior.
    """
    snapshot = (_snapshot_details(done, running, results)
                if native_call is not None else None)
    packed = None
    if snapshot is not None:
        batch, done_mask, failed_mask = snapshot
        packed = _decision(done_mask, failed_mask, int(error is not None),
                           native_call, effects)
    if packed is not None:
        first = (packed >> 16) & 15
        effect_fields = packed >> 24
        for lane, future, exc in batch:
            effect = (((effect_fields >> (2 * (lane - 1))) & 3)
                      if effect_fields else
                      1 if exc is None else 2 if lane == first else 3)
            running.pop(future)
            if effect == 1:
                results[lane] = future.result()
            elif effect == 2:
                error = exc
        if not after:
            return error, 0
        action = (packed >> 20) & 3
        if error is None and bool(cancel.is_set()):
            action = (packed >> 22) & 3
        return error, action
    error = collect(done, running, results, error)
    if not after:
        return error, 0
    has_error = error is not None
    cancelled = False if has_error else bool(cancel.is_set())
    expected = 2 if has_error else 1 if cancelled else 0
    action = native_action("ccc_after", expected, int(has_error), int(cancelled))
    return error, action
