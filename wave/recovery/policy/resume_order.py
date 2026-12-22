"""Optional topological certificate acceleration for validated recovery graphs.

The caller validates dependency structure before calling acyclic and supplies
its existing Python cycle check. Native failures and rejected certificates
always defer to that check; a native rejection alone never decides policy.
"""

try:
    from native_metrics import call as _native_call
except Exception:  # independently optional, including adapter import failures
    _native_call = None


def _valid_order(order, deps, lanes):
    """Verify a complete positive certificate against the original dependencies."""
    if type(order) is not int or order <= 0:
        return False
    if order >> (4 * len(lanes)):
        return False
    seen = set()
    for _ in range(len(lanes)):
        lane = order & 15
        order >>= 4
        if lane not in lanes or lane in seen:
            return False
        if any(pred not in seen for pred in deps[lane]):
            return False
        seen.add(lane)
    return order == 0 and seen == lanes


def acyclic(deps, lanes, fallback):
    """Check a validated graph using a native certificate or fallback(deps, lanes).

    Lane i occupies byte i-1 across two unsigned 32-bit words. The native
    implementation chooses the lowest ready lane each step; any independently
    verified topological order suffices to establish acyclicity here.
    """
    if _native_call is None:
        return fallback(deps, lanes)
    try:
        lo = 0
        hi = 0
        for lane in lanes:
            mask = 0
            for pred in deps[lane]:
                mask |= 1 << (pred - 1)
            if lane <= 4:
                lo |= mask << (8 * (lane - 1))
            else:
                hi |= mask << (8 * (lane - 5))
        order = _native_call("ccc_resume_order", len(lanes), lo, hi)
        if _valid_order(order, deps, lanes):
            return True
    except Exception:
        # Import, adapter, packing and certificate errors cannot reject a DAG.
        return fallback(deps, lanes)
    return fallback(deps, lanes)
