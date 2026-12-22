"""CCC orchestrator decision support."""

from native_decision import exact_int

try:
    from native_metrics import call as _native_call
except Exception:
    _native_call = None

_NATIVE_LIMIT = 8


def choose(states):
    """Return the sole interrupted index when every other state is done."""
    if type(states) is not list:
        return None

    count = len(states)
    use_native = _native_call is not None and count <= _NATIVE_LIMIT
    mask = 0
    selected = None
    for index, state in enumerate(states):
        if type(state) is not str:
            return None
        if state == "interrupted":
            if use_native:
                mask |= 1 << index
            elif selected is not None:
                return None
            else:
                selected = index
        elif state != "done":
            return None
    if not use_native:
        return selected

    # Replies are 1-based, with 0 meaning no sole interrupted state.
    native = exact_int(_native_call, "ccc_interrupt", count, mask)
    expected = 0 if mask & (mask - 1) else mask.bit_length()
    position = native if native == expected else expected
    return position - 1 if position else None
