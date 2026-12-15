"""CCC cost preview for Sol.

Returns exact integer estimates in tenths of a micro USD at reference
standard API rates (not billed amounts). Written tokens are implicitly
zero for Sol because they are not reported.
"""

_MAX_COUNT = 1000000000
_LONG_CONTEXT_THRESHOLD = 272000


def _valid_count(value):
    """Return True for exact built-in nonnegative ints within bounds."""
    return type(value) is int and 0 <= value <= _MAX_COUNT


def estimate(total, cached, output):
    """Estimate Sol cost in tenths of a micro USD.

    total includes cached tokens. Returns None for malformed input or
    when cached exceeds total. Never raises.
    """
    try:
        if not (_valid_count(total) and _valid_count(cached)
                and _valid_count(output)):
            return None
        if cached > total:
            return None
        uncached = total - cached
        if total > _LONG_CONTEXT_THRESHOLD:
            return 40 * uncached + 2 * cached + 150 * output
        return 20 * uncached + cached + 100 * output
    except Exception:
        return None
