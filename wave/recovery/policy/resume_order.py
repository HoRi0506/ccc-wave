"""Native topological certificates for validated recovery graphs.

The caller validates dependency structure before calling acyclic and supplies
its Python cycle check. Native failures and rejected certificates always defer
to that check; a native rejection alone never decides policy.
"""

try:
    from native_metrics import call as _native_call
except Exception:  # independently optional, including adapter import failures
    _native_call = None


def _valid_order(order, deps, lanes):
    """Verify a complete certificate against the live dependencies."""
    if type(order) is not int or order >> (4 * len(lanes)):
        return False  # the shift also leaves negative values nonzero
    seen = set()
    for _ in lanes:
        lane = order & 15
        if lane not in lanes or not seen.issuperset(deps[lane]):
            return False
        seen.add(lane)
        order >>= 4
    return seen == lanes  # a repeated lane leaves another one uncovered


def acyclic(deps, lanes, fallback):
    """Check a validated graph using a native certificate or fallback(deps, lanes).

    Lane i occupies byte i-1 across two unsigned 32-bit words. Any verified
    topological order establishes acyclicity, not only the native choice.
    """
    if _native_call is not None:
        try:
            rows = 0
            for lane in lanes:
                row = 0
                for pred in deps[lane]:
                    row |= 1 << (pred - 1)
                rows |= row << (8 * (lane - 1))
            order = _native_call(
                "ccc_resume_order", len(lanes), rows & 0xFFFFFFFF, rows >> 32
            )
            if _valid_order(order, deps, lanes):
                return True
        except Exception:
            # Adapter, packing and certificate errors cannot reject a DAG;
            # the Python check below decides.
            pass
    return fallback(deps, lanes)
