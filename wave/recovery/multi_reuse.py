"""Pure graph policy for reusing approved lanes.

reusable(deps, approved, failed) returns the sorted tuple of reusable lane
numbers, or () when any input is invalid. Inputs are never mutated and the
function never raises for malformed input.
"""

import resume_order as _resume_order

try:
    from native_metrics import call as _native_call
except Exception:  # optional accelerator; Python remains the safety check
    _native_call = None

_MIN_LANES = 3
_MAX_LANES = 8
_MISSING = object()


def _valid_deps(deps):
    """Return the frozenset of lane keys when deps is well formed, else None.

    Every key and predecessor is proven an exact in-range int before anything
    is hashed, so foreign __hash__ and __eq__ methods never run here.
    """
    if type(deps) is not dict or not _MIN_LANES <= len(deps) <= _MAX_LANES:
        return None
    n = len(deps)
    # Distinct exact ints within 1..=n are necessarily all of 1..=n.
    for lane in deps:
        if type(lane) is not int or not 1 <= lane <= n:
            return None
    for lane, preds in deps.items():
        if type(preds) is not tuple:
            return None
        seen = 1 << lane  # rejects self-dependencies along with duplicates
        for pred in preds:
            if type(pred) is not int or not 1 <= pred <= n or seen >> pred & 1:
                return None
            seen |= 1 << pred
    return frozenset(deps)


def _acyclic(deps, lanes):
    """Pure Python check: each pass must unblock a lane, so passes <= len(lanes)."""
    pending = lanes
    while pending:
        done = lanes.difference(pending)
        blocked = [lane for lane in pending if not done.issuperset(deps[lane])]
        if len(blocked) == len(pending):
            return False
        pending = blocked
    return True


def _lane_mask(value, lanes):
    """Snapshot an exact set of lane keys as a mask (lane i -> bit i-1).

    Validation and copying share one pass; empty or invalid input yields 0.
    """
    if type(value) is not set:
        return 0
    mask = 0
    for lane in value:
        if type(lane) is not int or lane not in lanes:
            return 0
        mask |= 1 << (lane - 1)
    return mask


def _native_mask(n, ok_mask, bad_mask, preds_mask):
    """Ask the native helper; any unusable answer becomes _MISSING."""
    if _native_call is None:
        return _MISSING
    try:
        result = _native_call("ccc_reuse", n, ok_mask, bad_mask, preds_mask)
    except Exception:  # optional helper failures use the independent Python result
        return _MISSING
    return result if type(result) is int and result >= 0 else _MISSING


def _check(deps, approved, failed):
    lanes = _valid_deps(deps)
    if lanes is None or not _resume_order.acyclic(deps, lanes, _acyclic):
        return ()
    # Only these immutable masks are used below, never the caller's sets.
    ok = _lane_mask(approved, lanes)
    bad = _lane_mask(failed, lanes)
    if not ok or not bad or ok & bad:
        return ()

    from lane_policy import predecessors
    n = len(lanes)
    preds = predecessors(deps, ok | bad)
    # Reuse is all or nothing: every selected predecessor must be approved.
    expected = 0 if preds & ~ok else ok
    native = _native_mask(n, ok, bad, preds)
    # Only exact agreement is accepted; missing or wrong answers use Python's.
    decision = native if native == expected else expected
    return tuple([lane for lane in range(1, n + 1) if decision >> (lane - 1) & 1])


def reusable(deps, approved, failed):
    """Return sorted reusable lane numbers, or () on any invalid input."""
    try:
        return _check(deps, approved, failed)
    except Exception:  # documented contract: malformed input never raises
        return ()
