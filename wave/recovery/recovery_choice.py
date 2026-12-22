"""CCC orchestrator decision support."""

from native_decision import exact_int

try:
    from native_metrics import call as _native_call
except Exception:
    _native_call = None

_NATIVE_LIMIT = 8


def sole_index(native_call, n, mask):
    """Return the index of mask's only set bit, or None if there is no sole bit.

    Replies are 1-based, with 0 meaning no sole bit. A missing, failed or
    disagreeing native reply can never change the answer given by the mask.
    """
    expected = 0 if mask & (mask - 1) else mask.bit_length()
    native = exact_int(native_call, "ccc_interrupt", n, mask)
    position = native if native == expected else expected
    return position - 1 if position else None


def choose(states):
    """Return the sole interrupted index when every other state is done."""
    if type(states) is not list:
        return None

    count = len(states)
    use_mask = count <= _NATIVE_LIMIT  # never build huge masks for large lists
    mask = 0
    selected = None
    for index, state in enumerate(states):
        if type(state) is not str:
            return None
        if state == "interrupted":
            if use_mask:
                mask |= 1 << index
            elif selected is not None:
                return None
            else:
                selected = index
        elif state != "done":
            return None
    return sole_index(_native_call, count, mask) if use_mask else selected
