"""Bounded local counters; complete=False means totals cover recorded calls only.

Missing stages are omitted, never synthesized as zero. Invalid token pairs and
addition overflow remain unknown. Callers serialize observe() with their lock.
"""

_LIMIT = 10**12
_PROVIDERS = ('codex', 'claude')
_STAGES = ('work', 'review', 'final', 'odyssey')
_FIELDS = ('calls', 'input', 'cached')


def _empty(complete=True):
    return {'complete': complete, 'codex': {}, 'claude': {}}


def _count(value):
    return value if type(value) is int and 0 <= value <= _LIMIT else None


def _row(value):
    if not isinstance(value, dict):
        return dict.fromkeys(_FIELDS), False
    calls = _count(value.get('calls'))
    incoming = _count(value.get('input'))
    cached = _count(value.get('cached'))
    if incoming is None or cached is None or cached > incoming:
        incoming = cached = None
    if calls == 0 and incoming is not None and incoming != 0:
        calls = incoming = cached = None
    row = dict(calls=calls, input=incoming, cached=cached)
    valid = len(value) == 3 and all(value is not None for value in row.values())
    return row, valid


def _normalize(value):
    result = _empty(False)
    if not isinstance(value, dict):
        return result
    result['complete'] = value.get('complete') is True and len(value) == 3
    for provider in _PROVIDERS:
        rows = value.get(provider)
        if not isinstance(rows, dict):
            result['complete'] = False
            continue
        stages = [stage for stage in _STAGES if stage in rows]
        if len(stages) != len(rows):
            result['complete'] = False
        for stage in stages:
            row, valid = _row(rows[stage])
            result[provider][stage] = row
            if not valid:
                result['complete'] = False
    return result


def _add(left, right):
    if left is None or right is None or left > _LIMIT - right:
        return None
    return left + right


def _combine(left, right):
    row, _ = _row({field: _add(left[field], right[field]) for field in _FIELDS})
    return row


def _merge(result, record):
    result['complete'] = result['complete'] and record['complete']
    for provider in _PROVIDERS:
        for stage, row in record[provider].items():
            previous = result[provider].get(stage)
            combined = dict(row) if previous is None else _combine(previous, row)
            result[provider][stage] = combined
            if any(value is None for value in combined.values()):
                result['complete'] = False


def _fresh(pulse, measured):
    usage = pulse.get('usage')
    untouched = usage is None or usage == [None, None, None]
    zero = (type(usage) is list and len(usage) == 3
            and all(type(value) is int and value == 0 for value in usage))
    return (type(measured) is int and measured == 0
            and _count(pulse.get('measured_cost_calls', 0)) == 0
            and (untouched or zero))


def observe(pulse, role, stage, sample, measured=0):
    """Record every measured attempt, including retries, without retaining raw data."""
    cache = (_normalize(pulse['role_cache']) if 'role_cache' in pulse
             else _empty(_fresh(pulse, measured)))
    provider = role.get('provider') if isinstance(role, dict) else role
    stage = 'work' if stage == 'explore' else stage
    if provider not in _PROVIDERS or stage not in _STAGES:
        cache['complete'] = False
    else:
        sample = sample if isinstance(sample, dict) else {}
        row, valid = _row(dict(calls=1, input=sample.get('input'), cached=sample.get('cached')))
        record = _empty(valid)
        record[provider][stage] = row
        _merge(cache, record)
    pulse['role_cache'] = cache


def summarize(frames):
    """Summarize pulse mappings; return None when every frame lacks the field.

    Percent is weighted by recorded input, never averaged across calls. Missing
    legacy frames make coverage incomplete while preserving recorded subtotals.
    """
    result = _empty()
    present = False
    for frame in frames:
        if not isinstance(frame, dict) or 'role_cache' not in frame:
            result['complete'] = False
            continue
        present = True
        _merge(result, _normalize(frame['role_cache']))
    if not present:
        return None
    for provider in _PROVIDERS:
        for row in result[provider].values():
            incoming, cached = row['input'], row['cached']
            row['percent'] = (100 * cached / incoming
                              if incoming is not None and incoming > 0 and cached is not None
                              else None)
    return result
