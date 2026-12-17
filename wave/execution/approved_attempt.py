"""Decide which turn of a single lane's work/review history is approved."""

try:
    from native_metrics import call as _native_call
except Exception:  # optional accelerator; Python remains authoritative
    _native_call = None

_PATTERNS = (
    (
        (("work", 0, "verified"), ("review", 0, "verified")),
        0,
    ),
    (
        (
            ("work", 0, "verified"),
            ("review", 0, "revise"),
            ("work", 1, "verified"),
            ("review", 1, "verified"),
        ),
        1,
    ),
    (
        (("work", 0, "failed"), ("work", 1, "verified"), ("review", 1, "verified")),
        1,
    ),
)

_EVENT_CODES = {
    ("work", 0, "verified"): 1,
    ("review", 0, "verified"): 2,
    ("review", 0, "revise"): 3,
    ("work", 1, "verified"): 4,
    ("review", 1, "verified"): 5,
    ("work", 0, "failed"): 6,
}
_NATIVE_SLOTS = 4
_NATIVE_TURNS = {0: None, 1: 0, 2: 1}
_MISSING = object()


def _normalize(rows):
    """Return rows as a tuple of tuples, or None if any type is not exact."""
    if type(rows) is not list:
        return None
    out = []
    for row in rows:
        if type(row) is not list or len(row) != 3:
            return None
        stage, turn, status = row[0], row[1], row[2]
        if type(stage) is not str or type(turn) is not int or type(status) is not str:
            return None
        out.append((stage, turn, status))
    return tuple(out)


def _encode(normalized):
    """Return right-zero-padded event codes, or None when not encodable.

    Unknown events and extra rows are never encoded, so they can never alias
    padding (0) or be truncated before reaching the native code.
    """
    if not 1 <= len(normalized) <= _NATIVE_SLOTS:
        return None
    codes = []
    for row in normalized:
        code = _EVENT_CODES.get(row)
        if code is None:
            return None
        codes.append(code)
    codes.extend([0] * (_NATIVE_SLOTS - len(codes)))
    return codes


def _native_turn(normalized):
    """Ask the optional native helper; return _MISSING on any doubt."""
    if _native_call is None:
        return _MISSING
    codes = _encode(normalized)
    if codes is None:
        return _MISSING
    try:
        result = _native_call("ccc_turn", *codes)
    except Exception:
        return _MISSING
    if type(result) is not int or result not in _NATIVE_TURNS:
        return _MISSING
    return _NATIVE_TURNS[result]


def _python_turn(normalized):
    """Original exact pattern match over normalized rows."""
    for pattern, turn in _PATTERNS:
        if normalized == pattern:
            return turn
    return None


def approved_turn(rows):
    """Return the approved turn (0 or 1) for an exact known history, else None.

    rows must be a built-in list of built-in lists [stage, turn, status] with
    exact str, int (not bool) and str types. The input is never mutated.
    A native answer is only used when it matches the original Python rules;
    otherwise the original Python result is returned (fail closed).
    """
    normalized = _normalize(rows)
    if normalized is None:
        return None
    native = _native_turn(normalized)
    expected = _python_turn(normalized)
    if native is not _MISSING and native == expected:
        return native
    return expected
