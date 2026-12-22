"""Optional batch classification; None asks the caller to use legacy equality."""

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
_APPROVED = (
    (('work', 0, 'verified'), ('review', 0, 'verified')),
    (('work', 0, 'verified'), ('review', 0, 'revise'),
     ('work', 1, 'verified'), ('review', 1, 'verified')),
    (('work', 0, 'failed'), ('work', 1, 'verified'),
     ('review', 1, 'verified')),
)


def classify(states, count):
    """Return checked (approved, failed) sets, or None without changing inputs.

    Only plain observations enter the encoder. The expected complete result is
    independently derived from history comparisons, not from encoded events.
    """
    if type(count) is not int or not 3 <= count <= 8:
        return None
    if type(states) is not dict or len(states) != count:
        return None
    if not all(type(lane) is int for lane in states):
        return None
    if not all(lane in states for lane in range(1, count + 1)):
        return None
    words = [0, 0, 0, 0]
    approved = failed = 0
    for lane in range(1, count + 1):
        steps = states[lane]
        if type(steps) is not list or not 1 <= len(steps) <= 4:
            return None
        history = []
        packed = 0
        for position, step in enumerate(steps):
            if type(step) is not list or len(step) != 3:
                return None
            stage, turn, status = step
            if type(stage) is not str or type(turn) is not int or type(status) is not str:
                return None
            observation = (stage, turn, status)
            code = _EVENTS.get(observation)
            if code is None:
                return None
            history.append(observation)
            packed |= code << (4 * position)
        bit = 1 << (lane - 1)
        if history == [('work', 0, 'pending')]:
            pass
        elif tuple(history) in _APPROVED:
            approved |= bit
        elif (history[0][0] == 'work'
              and history[-1][2] in ('revise', 'anchor', 'failed')
              and not any(stage == 'review' and status == 'verified'
                          for stage, _, status in history)):
            failed |= bit
        else:
            return None
        words[(lane - 1) // 2] |= packed << (16 * ((lane - 1) % 2))
    expected = approved | (failed << 8)
    if call is None:
        return None
    try:
        result = call('ccc_retry_lanes', count, *words)
    except Exception:
        # Optional native failures deliberately defer to the caller's old loop.
        return None
    if type(result) is not int or result != expected:
        return None
    return ({lane for lane in states if result & (1 << (lane - 1))},
            {lane for lane in states if (result >> 8) & (1 << (lane - 1))})
