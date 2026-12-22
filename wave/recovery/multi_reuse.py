"""Pure graph policy for reusing approved lanes.

reusable(deps, approved, failed) returns the sorted tuple of reusable lane
numbers, or () when any input is invalid. Inputs are never mutated and the
function never raises for malformed input.
"""

import resume_order as _resume_order

try:
    from native_metrics import call as _native_call
except Exception:  # optional accelerator; Python remains authoritative
    _native_call = None

_MIN_LANES = 3
_MAX_LANES = 8
_MISSING = object()


def _is_int(value):
    return type(value) is int


def _valid_deps(deps):
    """Return the frozenset of lane keys when deps is well formed, else None."""
    if type(deps) is not dict or not _MIN_LANES <= len(deps) <= _MAX_LANES:
        return None
    if not all(_is_int(lane) for lane in deps):
        return None
    lanes = frozenset(deps)
    if lanes != frozenset(range(1, len(deps) + 1)):
        return None
    for lane, preds in deps.items():
        if type(preds) is not tuple:
            return None
        if not all(_is_int(p) and p in lanes and p != lane for p in preds):
            return None
        if len(set(preds)) != len(preds):
            return None
    return lanes


def _acyclic(deps, lanes):
    """Pure Python check: each pass completes every lane whose deps are done.

    A DAG completes at least one new lane per pass, so len(lanes) passes suffice.
    """
    done = set()
    for _ in lanes:
        done |= {lane for lane in lanes if done.issuperset(deps[lane])}
    return len(done) == len(lanes)


def _valid_lane_set(value, lanes):
    """Return a frozenset copy of an exact nonempty set of lane keys, else None."""
    if type(value) is not set or not value:
        return None
    if not all(_is_int(item) and item in lanes for item in value):
        return None
    return frozenset(value)


def _mask(lanes):
    """Encode a set of validated lane numbers as a bit mask (lane i -> bit i-1)."""
    return sum(1 << (lane - 1) for lane in lanes)


def _native_mask(n, ok_mask, bad_mask, preds_mask):
    """Ask the optional native helper using prepared masks."""
    if _native_call is None:
        return _MISSING
    try:
        result = _native_call("ccc_reuse", n, ok_mask, bad_mask, preds_mask)
    except Exception:  # optional helper failures use the independent Python result
        return _MISSING
    if type(result) is not int or result < 0:
        return _MISSING
    return result


def _check(deps, approved, failed):
    lanes = _valid_deps(deps)
    if lanes is None or not _resume_order.acyclic(deps, lanes, _acyclic):
        return ()
    ok = _valid_lane_set(approved, lanes)
    bad = _valid_lane_set(failed, lanes)
    if ok is None or bad is None or ok & bad:
        return ()

    from lane_policy import predecessors
    ok_mask = _mask(ok)
    bad_mask = _mask(bad)
    preds_mask = predecessors(deps, ok_mask | bad_mask)
    # Reuse is all or nothing: every selected predecessor must be approved.
    expected = 0 if preds_mask & ~ok_mask else ok_mask
    native = _native_mask(len(lanes), ok_mask, bad_mask, preds_mask)
    # Only exact agreement is accepted; missing or wrong answers use Python's.
    decision = native if native == expected else expected
    return tuple(sorted(ok)) if decision else ()


def reusable(deps, approved, failed):
    """Return sorted reusable lane numbers, or () on any invalid input."""
    try:
        return _check(deps, approved, failed)
    except Exception:  # documented contract: malformed input never raises
        return ()
