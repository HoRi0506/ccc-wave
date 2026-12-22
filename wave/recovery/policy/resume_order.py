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
    width = 4 * len(lanes)
    if type(order) is not int or order <= 0 or order >> width:
        return False
    seen = set()
    for shift in range(0, width, 4):
        lane = (order >> shift) & 15
        if lane not in lanes or lane in seen or not seen.issuperset(deps[lane]):
            return False
        seen.add(lane)
    return True  # len(lanes) distinct known lanes, each after its predecessors


def acyclic(deps, lanes, fallback):
    """Check a validated graph using a native certificate or fallback(deps, lanes).

    Lane i occupies byte i-1 across two unsigned 32-bit words. The native
    implementation chooses the lowest ready lane each step; any independently
    verified topological order suffices to establish acyclicity here.
    """
    if _native_call is not None:
        try:
            # Validated predecessors are distinct, so summing sets each bit once.
            rows = sum(
                1 << (8 * (lane - 1) + pred - 1)
                for lane in lanes
                for pred in deps[lane]
            )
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
