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
