"""Per-call USD estimates, in tenths of a microdollar, never subscription charges.

Reference standard rates, checked 2026-12-15:
https://developers.openai.com/api/docs/models/gpt-6.1-sol
https://platform.claude.com/docs/en/about-claude/pricing
Codex writes are unavailable. Opus uses the 5-minute write estimate.
"""


def estimate(role, usage):
    if not isinstance(usage,dict):
        return None
    args = [usage.get(key) for key in ('input','cached','output')]
    identity = role.get('provider'),role.get('model')
    if identity==('codex','gpt-6.1-sol'):
        from sol_cost import estimate as sol
        return sol(*args)
    if identity==('claude','claude-opus-5-5'):
        from opus_cost import estimate as opus
        return opus(*args,usage.get('cache_write'))
    return None


def cache_saving(role, usage):
    if not isinstance(role, dict) or not isinstance(usage, dict):
        return None
    cost = estimate(role, usage)
    if cost is None:
        return None
    baseline_usage = usage.copy()
    baseline_usage['cached'] = 0
    baseline_usage['cache_write'] = 0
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


def previous_total(frame):
    """Only sum complete readings. Never treat an unobserved call as free."""
    pulse = frame.get('pulse') or {}
    prior = pulse.get('prior_cost', 0 if frame.get('revision') == 1 else -1)
    if type(prior) is not int or prior < 0:
        return -1
    values = [v for v in pulse.get('costs', []) if v is not None]
    if any(type(v) is not int or v < 0 for v in values):
        return -1
    if pulse.get('measured_cost_calls', len(values)) != frame.get('calls'):
        return -1
    total = prior + sum(values)
    return total if total <= 9_000_000_000_000_000 else -1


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
