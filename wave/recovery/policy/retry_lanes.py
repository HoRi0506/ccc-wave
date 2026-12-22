"""Optional batch classification; None asks the caller to use legacy equality."""

from native_decision import exact_int

try:
    from native_metrics import call
except Exception:
    # Loading the optional adapter must not disable the existing Python policy.
    call = None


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
_SLOTS = 4


def encode(steps, *, retry=True):
    """Return exact, zero-padded event codes, or None for unsupported rows.

    With retry=False, accept only codes 1 through 6 used by approved histories.
    Unknown events and extra rows cannot alias padding or be truncated.
    """
    if type(steps) is not list or not 1 <= len(steps) <= _SLOTS:
        return None
    codes = []
    for step in steps:
        if type(step) is not list or len(step) != 3:
            return None
        stage, turn, status = step
        if type(stage) is not str or type(turn) is not int or type(status) is not str:
            return None
        code = _EVENTS.get((stage, turn, status))
        if code is None or (not retry and code > 6):
            return None
        codes.append(code)
    return tuple(codes + [0] * (_SLOTS - len(codes)))


def failed_history(steps):
    """Whether nonempty steps ended in failure without any verified review."""
    return (steps[0][0] == 'work' and steps[-1][-1] in ('revise', 'anchor', 'failed')
            and not any(stage == 'review' and status == 'verified'
                        for stage, _, status in steps))


def reference(states):
    """Apply the legacy equality policy, returning sets or None on rejection."""
    from approved_attempt import approved_turn
    approved, failed = set(), set()
    for lane, steps in states.items():
        if steps == [['work', 0, 'pending']]:
            continue
        if approved_turn(steps) is not None:
            approved.add(lane)
        elif steps and failed_history(steps):
            failed.add(lane)
        else:
            return None
    return approved, failed


def classify(states, count):
    """Return checked (approved, failed) sets, or None without changing inputs.

    Only plain observations enter the encoder. The shared reference certifies
    approvals and failures before the complete native result is checked.
    """
    if call is None or type(count) is not int or not 3 <= count <= 8:
        return None
    if (type(states) is not dict or len(states) != count
            or not all(type(lane) is int and 1 <= lane <= count for lane in states)):
        return None
    words = [0, 0, 0, 0]
    for lane in range(1, count + 1):
        codes = encode(states[lane])
        if codes is None:
            return None
        for position, code in enumerate(codes):
            words[(lane - 1) // 2] |= code << (16 * ((lane - 1) % 2) + 4 * position)
    decision = reference(states)
    if decision is None:
        return None
    expected = sum(1 << (lane - 1 + 8 * group)
                   for group, lanes in enumerate(decision) for lane in lanes)
    # Optional native failures deliberately defer to the caller's old loop.
    result = exact_int(call, 'ccc_retry_lanes', count, *words)
    return decision if result == expected else None
