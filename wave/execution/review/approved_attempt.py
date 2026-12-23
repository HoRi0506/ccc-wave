"""Decide which turn of a single lane's work/review history is approved."""

from native_decision import exact_int

try:
    from native_metrics import call as _native_call
except Exception:  # optional accelerator; Python remains authoritative
    _native_call = None

# Event codes shared with the native library. Zero is reserved for padding.
_EVENTS = {
    ('work', 0, 'verified'): 1,
    ('review', 0, 'verified'): 2,
    ('review', 0, 'revise'): 3,
    ('work', 1, 'verified'): 4,
    ('review', 1, 'verified'): 5,
    ('work', 0, 'failed'): 6,
    ('work', 0, 'pending'): 7,
    ('work', 1, 'failed'): 8,
    ('work', 0, 'anchor'): 9,
    ('work', 1, 'anchor'): 10,
}
_SETTLED = 6  # Codes above this only occur in histories considered for retry.
_MAX_STEPS = 4

# Zero-padded event codes of every approved history -> ccc_turn result.
# The result is the approved turn + 1; 0 means the history is not approved.
_CERTIFICATES = {
    (1, 2, 0, 0): 1,
    (1, 3, 4, 5): 2,
    (6, 4, 5, 0): 2,
}


def encode(steps, *, retry=True):
    """Return four zero-padded event codes, or None for any inexact history.

    steps must be a built-in list of 1..4 built-in lists [stage, turn, status]
    with exact str, int (not bool) and str types. retry=False also rejects the
    events that only occur in unfinished or failed histories. Unknown events and
    extra steps are never encoded, so they cannot alias padding or be truncated.
    """
    if type(steps) is not list or not 1 <= len(steps) <= _MAX_STEPS:
        return None
    limit = len(_EVENTS) if retry else _SETTLED
    codes = []
    for step in steps:
        if type(step) is not list or [type(value) for value in step] != [str, int, str]:
            return None
        code = _EVENTS.get(tuple(step))
        if code is None or code > limit:
            return None
        codes.append(code)
    return tuple(codes + [0] * (_MAX_STEPS - len(codes)))


def _encode(rows):
    """Return codes for a settled history, or None for any inexact or unknown row."""
    return encode(rows, retry=False)


def _decide(codes):
    """Return the native result if it matches the certificate, else the latter."""
    expected = _CERTIFICATES.get(codes, 0)
    # The helper is optional; without an exact answer the certificate decides.
    result = exact_int(_native_call, "ccc_turn", *codes)
    return result if result == expected else expected


def approved_turn(rows):
    """Return the approved turn (0 or 1) for an exact known history, else None.

    rows must be a built-in list of built-in lists [stage, turn, status] with
    exact str, int (not bool) and str types. The input is never mutated.
    A native answer can never change the certificate decision (fail closed).
    """
    codes = _encode(rows)
    if codes is None:
        return None
    decision = _decide(codes)
    return decision - 1 if decision else None
