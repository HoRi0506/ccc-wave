"""CCC orchestrator decision support."""

_LIMIT = 10**12
_FIELDS = ("input", "cached", "cache_write")


def _is_count(value):
    """Return True when value is an exact int in 0..10**12."""
    return type(value) is int and 0 <= value <= _LIMIT


def write_total(samples):
    """Return the total cache_write across samples, or None if unknown.

    samples must be an exact non-empty list of exact dicts. Each dict needs
    exact int input, cached and cache_write in 0..10**12, with
    cached + cache_write <= input. Extra keys are ignored and nothing is
    mutated. Returns None for missing, invalid or empty input, or when the
    total exceeds 10**12. Zero means a measured zero.
    """
    if type(samples) is not list or not samples:
        return None
    total = 0
    for sample in samples:
        if type(sample) is not dict:
            return None
        if not all(_is_count(sample.get(field)) for field in _FIELDS):
            return None
        if sample["cached"] + sample["cache_write"] > sample["input"]:
            return None
        total += sample["cache_write"]
        if total > _LIMIT:
            return None
    return total
