"""CCC orchestrator decision support."""

try:
    from native_metrics import call as _native_call
except Exception:
    _native_call = None


_NATIVE_LIMIT = 8
_MISMATCH = object()


def _python_choice(states):
    """Original Python loop used for fallback and long inputs."""
    interrupted_index = None
    for index, state in enumerate(states):
        if type(state) is not str:
            return None
        if state == "interrupted":
            if interrupted_index is not None:
                return None
            interrupted_index = index
        elif state != "done":
            return None
    return interrupted_index


def _encode_mask(states):
    """Validate entries and return the interrupted bit mask, or None if invalid."""
    mask = 0
    for index, state in enumerate(states):
        if type(state) is not str:
            return None
        if state == "interrupted":
            mask |= 1 << index
        elif state != "done":
            return None
    return mask


def _expected_result(mask):
    """Return the 1-based sole interrupted index for mask, else 0."""
    if mask != 0 and mask & (mask - 1) == 0:
        return mask.bit_length()
    return 0


def _native_decode(count, mask):
    """Call native code and return the decoded index, or _MISMATCH."""
    try:
        result = _native_call("ccc_interrupt", count, mask)
    except Exception:
        return _MISMATCH
    if type(result) is not int or result != _expected_result(mask):
        return _MISMATCH
    return None if result == 0 else result - 1


def choose(states):
    """Return the sole interrupted index when every other state is done."""
    if type(states) is not list:
        return None

    count = len(states)
    if count > _NATIVE_LIMIT or _native_call is None:
        return _python_choice(states)

    mask = _encode_mask(states)
    if mask is None:
        return None

    decoded = _native_decode(count, mask)
    if decoded is _MISMATCH:
        return _python_choice(states)
    return decoded
