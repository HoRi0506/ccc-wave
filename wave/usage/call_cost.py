"""Aggregate model estimates for dashboard rows and revisions."""
from agent_cost import estimate

_COST_LIMIT = 9_000_000_000_000_000


def cache_saving(role, usage):
    if not isinstance(role, dict) or not isinstance(usage, dict):
        return None
    cost = estimate(role, usage)
    if cost is None:
        return None
    baseline_usage = usage.copy()
    baseline_usage['cached'] = 0
    baseline_usage['cache_write'] = baseline_usage['cache_hour'] = 0
    baseline = estimate(role, baseline_usage)
    if baseline is None:
        return None
    return baseline - cost


def accumulate(frame, key, amount):
    # Workbench exploration and implementation can share a single display row.
    # Keep missing measurements unknown, even when another call succeeded.
    rows = frame['rows']
    index = next((i for i,r in enumerate(rows) if tuple(r[:3])==key),None)
    if index is None:
        return
    costs = frame['pulse'].setdefault('costs',[])
    while len(costs)<=index:
        costs.append(None)
    if amount is None or costs[index]==-1:
        costs[index] = -1
    else:
        costs[index] = (costs[index] or 0)+amount


def _native_total(prior, values):
    """Synchronously sum validated integers using one owned bounded buffer."""
    try:
        import ctypes
        from native_metrics import _load
        functions = _load()
        function = functions.get('ccc_cost_sum') if functions is not None else None
        if function is None:
            return None
        buffer = (ctypes.c_int64 * 256)()
        total = prior
        size = 0
        for value in values:
            if value is None:
                continue
            buffer[size] = value
            size += 1
            if size == 256:
                total = function(total, size, buffer)
                if type(total) is not int or not -1 <= total <= _COST_LIMIT:
                    return None
                if total == -1:
                    return -1
                size = 0
        if size:
            tail = (ctypes.c_int64 * size).from_buffer(buffer)
            total = function(total, size, tail)
            if type(total) is not int or not -1 <= total <= _COST_LIMIT:
                return None
        return total
    except Exception:
        return None


def previous_total(frame):
    """Only sum complete readings. Never treat an unobserved call as free."""
    pulse = frame.get('pulse') or {}
    prior = pulse.get('prior_cost', 0 if frame.get('revision') == 1 else -1)
    if type(prior) is not int or prior < 0:
        return -1
    costs = pulse.get('costs', [])
    # Preserve eager, complete iteration for arbitrary iterables. Plain lists
    # can be read twice without allocating a filtered copy.
    plain_list = type(costs) is list
    values = costs if plain_list else [v for v in costs if v is not None]
    count = 0
    bounded = True
    for value in values:
        if value is None:
            continue
        if type(value) is not int or value < 0:
            return -1
        count += 1
        if value > _COST_LIMIT:
            bounded = False
    if pulse.get('measured_cost_calls', count) != frame.get('calls'):
        return -1
    if prior > _COST_LIMIT:
        return -1
    if not count:
        return prior
    if plain_list and bounded:
        total = _native_total(prior, values)
        if total is not None:
            return total
    # Restart from the original prior even after a partially successful native
    # sum. Filtering here stays lazy for plain lists, including on fallback.
    total = prior + sum(v for v in values if v is not None)
    return total if total <= _COST_LIMIT else -1


def prior_cost(history, current):
    from plan import load
    revision = current['revision'] - 1
    folder = history if revision == 1 else history / f'revision-{revision}'
    try:
        old = load(folder / 'frame.json')
        if old['revision'] == revision and old['id'] == current['id'] and old.get('session') == current.get('session'):
            return previous_total(old)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return -1
