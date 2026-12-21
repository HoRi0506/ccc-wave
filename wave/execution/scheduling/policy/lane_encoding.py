"""Pure encoding of small scheduler states as exact native integers.

Inputs are mutable and caller-owned, so every call revalidates all of them and
nothing is cached. Values are accepted by exact type before any comparison, so
foreign objects are never compared, hashed or converted. Unusual input yields
None, which tells the caller to use the Python scheduler.
"""

_MAX_NATIVE_LANES = 8


def _is_lane(value, n):
    return type(value) is int and 1 <= value <= n


def _lane_mask(lanes, n):
    """Pack in-range exact int lanes into a bit mask, or None if unusual."""
    mask = 0
    for lane in lanes:
        if type(lane) is not int or not 1 <= lane <= n:
            return None
        mask |= 1 << lane
    return mask >> 1  # Lane 1 is bit 0.


def _dependency_rows(deps):
    """Return (n, rows) for a plain contiguous 1..n deps dict, else None."""
    if type(deps) is not dict:
        return None
    n = len(deps)
    if not 1 <= n <= _MAX_NATIVE_LANES:
        return None
    rows = [0] * _MAX_NATIVE_LANES
    # Bounds are inlined here: this loop dominates the cost of each encode.
    for lane, preds in deps.items():
        if type(lane) is not int or not 1 <= lane <= n:
            return None
        kind = type(preds)
        if kind is not tuple and kind is not list:
            return None
        if preds:
            row = 0
            for pred in preds:
                if type(pred) is not int or not 1 <= pred <= n:
                    return None
                row |= 1 << pred
            rows[lane - 1] = row >> 1
    return n, rows


def _encode(deps, results, running_lanes):
    """Encode scheduler state as exact native ints, or None to fall back."""
    if type(results) is not dict or type(running_lanes) is not set:
        return None
    shape = _dependency_rows(deps)
    if shape is None:
        return None
    n, rows = shape
    done = _lane_mask(results, n) if results else 0
    busy = _lane_mask(running_lanes, n) if running_lanes else 0
    if done is None or busy is None:
        return None
    r1, r2, r3, r4, r5, r6, r7, r8 = rows
    lo = r1 | (r2 << 8) | (r3 << 16) | (r4 << 24)
    hi = r5 | (r6 << 8) | (r7 << 16) | (r8 << 24)
    return n, rows, lo, hi, done, busy
