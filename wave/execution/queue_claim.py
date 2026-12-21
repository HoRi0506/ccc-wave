"""Pure queue-claim policy with an optional, cross-checked native mirror."""

try:
    import native_metrics
except Exception:  # optional accelerator: Python policy below is authoritative
    native_metrics = None


def _native_code(resume, pending, held):
    """Return the raw native result, or None when it is unavailable.

    Failures are deliberately not raised: the caller always holds the
    independently computed Python answer, so no decision depends on them.
    """
    if native_metrics is None:
        return None
    try:
        return native_metrics.call(
            "ccc_queue_claim", int(resume), int(pending), int(held))
    except Exception:
        return None


def claimable(mode, pending, held):
    """Decide whether a claim may be admitted.

    Pure policy check. Returns True only when mode is exactly the str
    'queue' with pending False, or exactly 'resume' with pending True,
    and held is False. Both flags must be exact bool instances.
    Any other type or value (including unhashable inputs) yields False
    without consulting the native library. A native result is adopted only
    when it is an exact int equal to the Python expectation.
    """
    if type(mode) is not str:
        return False
    if type(pending) is not bool or type(held) is not bool:
        return False
    if mode != 'queue' and mode != 'resume':
        return False
    resume = mode == 'resume'
    expected = not held and pending is resume
    code = _native_code(resume, pending, held)
    if type(code) is int and code == int(expected):
        return code == 1
    return expected
