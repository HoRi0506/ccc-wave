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
    if type(deps) is not dict:
        return None
    size = len(deps)
    if size < _MIN_LANES or size > _MAX_LANES:
        return None
    keys = list(deps.keys())
    if not all(_is_int(k) for k in keys):
        return None
    lanes = frozenset(keys)
    if lanes != frozenset(range(1, size + 1)):
        return None
    for lane in keys:
        preds = deps[lane]
        if type(preds) is not tuple:
            return None
        if not all(_is_int(p) for p in preds):
            return None
        if len(set(preds)) != len(preds):
            return None
        for pred in preds:
            if pred == lane or pred not in lanes:
                return None
    return lanes


def _acyclic(deps, lanes):
    """Kahn's algorithm over validated deps; True when no cycle exists."""
    remaining = {lane: len(deps[lane]) for lane in lanes}
    users = {lane: [] for lane in lanes}
    for lane in lanes:
        for pred in deps[lane]:
            users[pred].append(lane)
    ready = [lane for lane in lanes if remaining[lane] == 0]
    seen = 0
    while ready:
        lane = ready.pop()
        seen += 1
        for user in users[lane]:
            remaining[user] -= 1
            if remaining[user] == 0:
                ready.append(user)
    return seen == len(lanes)


def _valid_lane_set(value, lanes):
    """Return a frozenset copy of an exact nonempty set of lane keys, else None."""
    if type(value) is not set or not value:
        return None
    items = list(value)
    if not all(_is_int(item) for item in items):
        return None
    if not all(item in lanes for item in items):
        return None
    return frozenset(items)


def _mask(lanes):
    """Encode validated lane numbers as a bit mask (lane i -> bit i-1)."""
    value = 0
    for lane in lanes:
        value |= 1 << (lane - 1)
    return value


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
    predecessors_ok = (preds_mask & ~ok_mask) == 0
    expected_mask = ok_mask if predecessors_ok else 0
    native = _native_mask(len(lanes), ok_mask, bad_mask, preds_mask)
    # Exact equality rejects omissions, extra bits and an incorrect zero.
    if native is not _MISSING and native == expected_mask:
        return tuple(sorted(ok)) if native else ()
    # Native missing, failed or disagreeing: the independent Python result wins.
    return tuple(sorted(ok)) if predecessors_ok else ()


def reusable(deps, approved, failed):
    """Return sorted reusable lane numbers, or () on any invalid input."""
    try:
        return _check(deps, approved, failed)
    except Exception:
        return ()
