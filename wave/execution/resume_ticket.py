"""Eligibility for a single automatic waiter reconnection."""

_HEX = frozenset("0123456789abcdef")
_SIGKILL = -9
_MAX_WAITING = 8


def _is_ticket(value):
    """Return True iff value is an exact str of 64 lowercase ASCII hex digits."""
    return type(value) is str and len(value) == 64 and all(c in _HEX for c in value)


def eligible(exit_code, ticket, waiting, attempts):
    """Return True iff a single automatic reconnection is allowed.

    Pure predicate with no side effects; it never launches anything.
    """
    if type(exit_code) is not int or exit_code != _SIGKILL:
        return False
    if type(attempts) is not int or attempts != 0:
        return False
    if not _is_ticket(ticket):
        return False
    if type(waiting) is not list or not 1 <= len(waiting) <= _MAX_WAITING:
        return False
    for item in waiting:
        if not _is_ticket(item):
            return False
    if len(set(waiting)) != len(waiting):
        return False
    return ticket in waiting
