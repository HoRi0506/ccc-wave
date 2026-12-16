"""Decide which turn of a single lane's work/review history is approved."""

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


def approved_turn(rows):
    """Return the approved turn (0 or 1) for an exact known history, else None.

    rows must be a built-in list of built-in lists [stage, turn, status] with
    exact str, int (not bool) and str types. The input is never mutated.
    """
    normalized = _normalize(rows)
    if normalized is None:
        return None
    for pattern, turn in _PATTERNS:
        if normalized == pattern:
            return turn
    return None
