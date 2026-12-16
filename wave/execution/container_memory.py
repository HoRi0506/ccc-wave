"""CCC orchestrator decision support.

Computes remaining container memory from raw cgroup v2 values.
"""

_DIGITS = "0123456789"
_MAX_DIGITS = 20


def _parse_bytes(raw):
    """Return a non-negative int from a raw decimal string, or None if invalid."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text or len(text) > _MAX_DIGITS:
        return None
    for char in text:
        if char not in _DIGITS:
            return None
    return int(text)


def remaining(limit, used):
    """Return (remaining_bytes, limit_bytes) from memory.max and memory.current.

    Returns (None, None) when either value is None or invalid, when the limit
    is the 'max' sentinel, or when the limit is zero. Remaining never drops
    below zero.
    """
    limit_bytes = _parse_bytes(limit)
    used_bytes = _parse_bytes(used)
    if limit_bytes is None or used_bytes is None or limit_bytes == 0:
        return (None, None)
    return (max(0, limit_bytes - used_bytes), limit_bytes)
