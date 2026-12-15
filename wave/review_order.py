"""Order check for review gating.

Public pure function ``after_reviews`` decides whether a new worker call
ordinal comes strictly after the passing review ordinal of every required
direct predecessor lane. Only ordering is checked here; the host validates
the DAG, reviewer identity, session, verdict and global ordinal uniqueness.
"""

LANE_MIN = 1
LANE_MAX = 8
ORDINAL_MIN = 1
ORDINAL_MAX = 42


def _is_exact_int_in(value, low, high):
    """Return True if value is a built-in int (not bool or subclass) in range."""
    return type(value) is int and low <= value <= high


def _is_lane(value):
    return _is_exact_int_in(value, LANE_MIN, LANE_MAX)


def _is_ordinal(value):
    return _is_exact_int_in(value, ORDINAL_MIN, ORDINAL_MAX)


def _valid_required(required):
    if type(required) is not tuple:
        return False
    seen = set()
    for lane in required:
        if not _is_lane(lane) or lane in seen:
            return False
        seen.add(lane)
    return True


def _valid_passed(passed, ordinal):
    if type(passed) is not dict:
        return False
    seen = set()
    for lane, done in passed.items():
        if not _is_lane(lane) or not _is_ordinal(done):
            return False
        if done == ordinal or done in seen:
            return False
        seen.add(done)
    return True


def after_reviews(required, passed, ordinal):
    """Return True iff inputs are well formed and every required lane passed
    review at an ordinal strictly below ``ordinal``.

    Invalid input of any kind yields False. Inputs are never mutated.
    """
    try:
        if not _is_ordinal(ordinal):
            return False
        if not _valid_required(required):
            return False
        if not _valid_passed(passed, ordinal):
            return False
        for lane in required:
            done = passed.get(lane)
            if done is None or not done < ordinal:
                return False
        return True
    except Exception:
        return False
