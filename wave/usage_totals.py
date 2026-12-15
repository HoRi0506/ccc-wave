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
