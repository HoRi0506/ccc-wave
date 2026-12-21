"""Queue ticket positions and eligibility for a single automatic waiter reconnection."""

try:
    import native_metrics
except ImportError:  # optional accelerator; the Python result stays authoritative
    native_metrics = None

_HEX = frozenset("0123456789abcdef")
_SIGKILL = -9
_MAX_WAITING = 8


def _is_ticket(value):
    """Return True iff value is an exact str of 64 lowercase ASCII hex digits."""
    return type(value) is str and len(value) == 64 and all(c in _HEX for c in value)


def ticket_position(ticket, waiting, resume=False):
    """Return the 1-based position of ticket, 0 when absent, -1 for unsupported input.

    Supported input is an exact str and an exact list of 0..8 unique exact strs.
    Callers asking for resume must already have checked exit status and attempts.
    Only integers reach the native export. A missing, failing or disagreeing
    export never changes the independently computed Python result.
    """
    if type(resume) is not bool or type(ticket) is not str:
        return -1
    if type(waiting) is not list or len(waiting) > _MAX_WAITING:
        return -1
    if any(type(item) is not str for item in waiting) or len(set(waiting)) != len(waiting):
        return -1
    expected = waiting.index(ticket) + 1 if ticket in waiting else 0
    mask = sum(1 << lane for lane, item in enumerate(waiting) if item == ticket)
    mode, status = (1, _SIGKILL) if resume else (0, 0)
    try:
        native = native_metrics.call(
            'ccc_ticket_position', mode, status, 0, len(waiting), mask)
    except Exception:  # optional export: fall back to the known Python result
        return expected
    return native if type(native) is int and native == expected else expected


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
    return ticket_position(ticket, waiting, resume=True) > 0
