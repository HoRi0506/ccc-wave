"""Pure recovery policy predicates with optional validated native results.

Both functions return exact bools and never raise for invalid input types,
including unhashable values. Locks, revalidation, sessions, approval and
execution are handled by the host outside this module.
"""

from native_decision import exact_int

try:
    from native_metrics import call as _native_call
except Exception:
    _native_call = None


def _validated(native, expected):
    """Return the native reply as a bool when it matches expected, else expected."""
    return native == 1 if native == int(expected) else expected


def retryable(phase, revision, carried, total):
    """Return True iff phase is exactly 'go', revision == 1 and
    1 <= carried < total <= 8, with all numeric args exact ints."""
    if type(phase) is not str or phase != "go":
        return False
    numbers = (revision, carried, total)
    if not all(type(value) is int for value in numbers):
        return False

    native = None
    # The native export takes i64 arguments only.
    if all(-(1 << 63) <= value < (1 << 63) for value in numbers):
        native = exact_int(_native_call, "ccc_retryable", 1, revision, carried, total)
    return _validated(native, revision == 1 and 1 <= carried < total <= 8)


def removable(state, watched):
    """Return True iff state is exactly 'recoverable' and watched is False."""
    if type(state) is not str or state != "recoverable":
        return False
    if type(watched) is not bool:
        return False
    native = exact_int(_native_call, "ccc_remove", 1, int(watched))
    return _validated(native, not watched)
