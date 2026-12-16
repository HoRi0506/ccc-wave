"""CCC orchestrator decision support.

Summarize orchestrator call rows per provider. Units are raw cost
integers in 1e-7 USD as reported; this is not a billing statement.
"""


def summarize(rows):
    """Return per-provider call counts and cost units.

    rows: list of (provider, stage, cost) tuples. stage is 'work',
    'odyssey', 'review' or 'final'; cost is a nonnegative int or None
    when unavailable. Only providers present appear in the result.
    units is None if any cost for that provider is unavailable.
    The input is not mutated.
    """
    summary = {}
    for provider, stage, cost in rows:
        entry = summary.setdefault(
            provider, {"calls": 0, "workers": 0, "checks": 0, "units": 0}
        )
        entry["calls"] += 1
        if stage == "work":
            entry["workers"] += 1
        else:
            entry["checks"] += 1
        if cost is None:
            entry["units"] = None
        elif entry["units"] is not None:
            entry["units"] += cost
    return summary
