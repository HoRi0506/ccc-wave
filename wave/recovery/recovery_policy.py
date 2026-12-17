"""Pure recovery policy predicates with optional validated native results.

Both functions return exact bools and never raise for invalid input types,
including unhashable values. Locks, revalidation, sessions, approval and
execution are handled by the host outside this module.
"""

try:
    from native_metrics import call as _native_call
except Exception:
    _native_call = None


def _is_exact_int(value):
    return type(value) is int


def _is_exact_str(value):
    return type(value) is str


def _fits_i64(value):
    return -(1 << 63) <= value < (1 << 63)


def _call_native(name, *args):
    if _native_call is None:
        return None
    try:
        result = _native_call(name, *args)
    except Exception:
        return None
    return result if type(result) is int else None


def retryable(phase, revision, carried, total):
    """Return True iff phase is exactly 'go', revision == 1 and
    1 <= carried < total <= 8, with all numeric args exact ints."""
    if not _is_exact_str(phase) or phase != "go":
        return False
    if not (_is_exact_int(revision) and _is_exact_int(carried) and _is_exact_int(total)):
        return False

    result = None
    if _fits_i64(revision) and _fits_i64(carried) and _fits_i64(total):
        result = _call_native("ccc_retryable", int(phase == "go"), revision, carried, total)

    expected = revision == 1 and 1 <= carried < total <= 8
    if result in (0, 1) and result == int(expected):
        return result == 1
    return expected


def removable(state, watched):
    """Return True iff state is exactly 'recoverable' and watched is False."""
    if not _is_exact_str(state) or state != "recoverable":
        return False
    if type(watched) is not bool:
        return watched is False

    result = _call_native("ccc_remove", int(state == "recoverable"), int(watched))
    expected = watched is False
    if result in (0, 1) and result == int(expected):
        return result == 1
    return expected
