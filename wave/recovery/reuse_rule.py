"""Pure lane reuse selection rule.

select_lane(rows, groups) returns the 1-based lane whose approved work may be
reused for further checks, or None when reuse is not allowed or the input is
malformed. Frame and receipt validation are the caller's responsibility.
"""

LANES = (1, 2)
TURNS = (0, 1)
TRACKED = ("work", "review", "checks", "final")
BLOCKING = ("checks", "final")
FAILED_STATUSES = ("anchor", "failed", "revise")
ALLOWED_GROUPS = ([[1, 2]], [[1], [2]], [[2], [1]])
ROW_TYPES = (str, int, int, str, str, str)


def _exact_int(value):
    return type(value) is int


def _valid_groups(groups):
    if type(groups) is not list:
        return False
    for level in groups:
        if type(level) is not list:
            return False
        if not all(_exact_int(item) for item in level):
            return False
    return any(groups == allowed for allowed in ALLOWED_GROUPS)


def _valid_row(row):
    if type(row) is not list or len(row) != len(ROW_TYPES):
        return False
    return all(type(value) is kind for value, kind in zip(row, ROW_TYPES))


def _verified_review(row):
    return row[0] == "review" and row[3] == "verified"


def _approved_attempt(lane_rows):
    from approved_attempt import approved_turn
    return approved_turn([[r[0],r[2],r[3]] for r in lane_rows])


def _denied(lane_rows):
    if not any(row[0] == "work" for row in lane_rows):
        return False
    if any(_verified_review(row) for row in lane_rows):
        return False
    return lane_rows[-1][3] in FAILED_STATUSES


def _partition(rows):
    """Return per-lane filtered rows, or None if reuse is impossible."""
    by_lane = {lane: [] for lane in LANES}
    for row in rows:
        if not _valid_row(row):
            return None
        stage = row[0]
        if stage not in TRACKED:
            continue
        if stage in BLOCKING:
            return None
        if row[1] not in LANES or row[2] not in TURNS:
            return None
        by_lane[row[1]].append(row)
    return by_lane


def _native_choice(lane, first_mask, pending, denied, expected):
    """Return the native decision only when it is an exact int equal to expected.

    The native library is optional, so any failure keeps the Python decision;
    it can never widen or narrow what Python allows.
    """
    try:
        import native_metrics
        result = native_metrics.call(
            "ccc_reuse_lane", lane, first_mask, int(bool(pending)), int(denied))
    except Exception:
        return expected
    if type(result) is int and result == expected:
        return result
    return expected


def select_lane(rows, groups, *, interrupted=False):
    if not _valid_groups(groups) or type(rows) is not list:
        return None
    by_lane = _partition(rows)
    if by_lane is None:
        return None
    approved = [
        lane for lane in LANES
        if any(_verified_review(row) for row in by_lane[lane])
    ]
    if len(approved) != 1:
        return None
    lane = approved[0]
    other = LANES[1] if lane == LANES[0] else LANES[0]
    if _approved_attempt(by_lane[lane]) is None:
        return None
    waiting = by_lane[other]
    pending = (interrupted and len(waiting)==1 and waiting[0][:4]==['work',other,0,'pending'])
    if type(interrupted) is not bool:
        # Truth tests may have side effects: keep the short-circuit order as is.
        if not pending and not _denied(waiting):
            return None
        if len(groups) > 1 and lane not in groups[0]:
            return None
        return lane
    denied = False if pending else _denied(waiting)
    first_mask = sum(1 << (item - 1) for item in groups[0])
    in_first = first_mask & (1 << (lane - 1)) != 0
    expected = lane if (pending or denied) and in_first else 0
    return _native_choice(lane, first_mask, pending, denied, expected) or None
