"""Aggregate normalized per-call usage samples into totals."""

LIMIT = 10 ** 12
FIELDS = ("input", "output", "cached")


def _valid(value):
    return type(value) is int and 0 <= value <= LIMIT


def totals(samples):
    """Return {input, output, cached, hit} aggregated over samples.

    A field total is None unless samples is a non-empty list in which every
    sample is a dict holding an exact int (not bool) in 0..10**12 for that
    field and the total does not exceed 10**12. The cached total is also None
    if any sample with valid input and cached reports cached > input. The hit
    value is the cached percentage of input, rounded to 1 decimal place. It
    requires both totals and input > 0.
    """
    result = {"input": None, "output": None, "cached": None, "hit": None}
    if not isinstance(samples, list) or not samples:
        return result
    for field in FIELDS:
        if all(isinstance(s, dict) and _valid(s.get(field)) for s in samples):
            total = sum(s[field] for s in samples)
            if total <= LIMIT:
                result[field] = total
    if result["cached"] is not None and any(
        isinstance(s, dict)
        and _valid(s.get("input"))
        and _valid(s.get("cached"))
        and s["cached"] > s["input"]
        for s in samples
    ):
        result["cached"] = None
    inp, cached = result["input"], result["cached"]
    if inp is not None and cached is not None and inp > 0:
        result["hit"] = round(100 * cached / inp, 1)
    return result


def _valid_pair(inp, cached):
    return _valid(inp) and _valid(cached) and cached <= inp


def add_usage(previous, sample):
    """Return a new [total_input, total_cached] list.

    previous is None (treated as zero totals) or a list of two exact ints
    (not bool) in 0..LIMIT with cached <= input. sample is a dict holding
    input and cached under the same rules; extra keys are ignored. Any
    invalid, missing or unknown value, or a sum above LIMIT, yields
    [None, None].
    """
    unknown = [None, None]
    if previous is None:
        prev_input, prev_cached = 0, 0
    elif isinstance(previous, list) and len(previous) == 2:
        prev_input, prev_cached = previous[0], previous[1]
    else:
        return unknown
    if not _valid_pair(prev_input, prev_cached):
        return unknown
    if not isinstance(sample, dict):
        return unknown
    if 'input' not in sample or 'cached' not in sample:
        return unknown
    inp, cached = sample['input'], sample['cached']
    if not _valid_pair(inp, cached):
        return unknown
    total_input = prev_input + inp
    total_cached = prev_cached + cached
    if total_input > LIMIT or total_cached > LIMIT:
        return unknown
    return [total_input, total_cached]
