"""Pure recovery policy predicates.

Both functions return exact bools and never raise for invalid input types,
including unhashable values. Locks, revalidation, sessions, approval and
execution are handled by the host outside this module.
"""


def _is_exact_int(value):
    return type(value) is int


def _is_exact_str(value):
    return type(value) is str


def retryable(phase, revision, carried, total):
    """Return True iff phase is exactly 'go', revision == 1 and
    1 <= carried < total <= 8, with all numeric args exact ints."""
    if not _is_exact_str(phase) or phase != "go":
        return False
    if not (_is_exact_int(revision) and _is_exact_int(carried) and _is_exact_int(total)):
        return False
    if revision != 1:
        return False
    return bool(1 <= carried < total <= 8)


def removable(state, watched):
    """Return True iff state is exactly 'recoverable' and watched is False."""
    if not _is_exact_str(state) or state != "recoverable":
        return False
    return watched is False
