"""Shared lane policies with optional native acceleration.

Each policy derives its own answer first. A native result counts only when it is
an exact int equal to that answer, so a missing, failing, malformed or wrong
helper can never change the outcome.
"""


def _confirmed(expected, name, *args):
    """Return the native result when it agrees with expected, else expected."""
    try:
        from native_metrics import call
        result = call(name, *args)
    except Exception:
        # Optional acceleration: the derived answer is already authoritative.
        return expected
    if type(result) is int and result == expected:
        return result
    return expected


def shape(n, first_mask):
    """Classify 1 or 2 lanes by the mask of lanes in the first group.

    0: every lane starts together, 1: first then second, 2: second then first.
    """
    if type(n) is not int or type(first_mask) is not int or n not in (1, 2):
        raise ValueError("unsupported shape")
    full = (1 << n) - 1
    if not 1 <= first_mask <= full:
        raise ValueError("unsupported shape")
    expected = 0 if first_mask == full else first_mask
    return _confirmed(expected, "ccc_lane_shape", n, first_mask)


def predecessors(deps, selected_mask):
    """Return the mask of direct predecessors of the selected lanes.

    deps must already be validated: keys 1..n (n <= 8) mapped to tuples of
    distinct lane numbers. Lane i is bit i-1 in every mask.
    """
    from handoff import pack_rows
    rows = [
        sum(1 << (pred - 1) for pred in deps[lane])
        for lane in range(1, len(deps) + 1)
    ]
    expected = 0
    for index, row in enumerate(rows):
        if selected_mask & (1 << index):
            expected |= row
    lo, hi = pack_rows(rows)
    return _confirmed(expected, "ccc_lane_predecessors", lo, hi, selected_mask)
