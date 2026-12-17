"""CCC orchestrator decision support."""

try:
    from . import native_metrics as _ccc_native
except Exception:
    try:
        import native_metrics as _ccc_native
    except Exception:
        _ccc_native = None

_LIMIT = 10**12
_FIELDS = ("input", "cached", "cache_write")


def _is_count(value):
    """Return True when value is an exact int in 0..10**12."""
    return type(value) is int and 0 <= value <= _LIMIT


def _native_ready():
    try:
        return _ccc_native is not None and _ccc_native.available()
    except Exception:
        return False


def _plain_rows(samples):
    if type(samples) is not list or not samples:
        return False
    return all(
        type(sample) is dict and all(type(key) is str for key in sample)
        for sample in samples
    )


def _native_write_sum(samples):
    """Return a 1-tuple with the native total (None if invalid), or None."""
    count = _ccc_native.count
    rows = [
        (count(s.get("input")), -1, count(s.get("cached")),
         count(s.get("cache_write")))
        for s in samples
    ]
    try:
        sums = _ccc_native.sum_columns(rows, (3,))
    except Exception:
        return None
    if sums is None:
        return None
    total = sums[0]
    return (total if type(total) is int and 0 <= total <= _LIMIT else None,)


def write_total(samples):
    """Return the total cache_write across samples, or None if unknown.

    samples must be an exact non-empty list of exact dicts. Each dict needs
    exact int input, cached and cache_write in 0..10**12, with
    cached + cache_write <= input. Extra keys are ignored and nothing is
    mutated. Returns None for missing, invalid or empty input, or when the
    total exceeds 10**12. Zero means a measured zero.
    """
    if _native_ready() and _plain_rows(samples):
        native = _native_write_sum(samples)
        if native is not None:
            return native[0]
    return _python_write_total(samples)


def _python_write_total(samples):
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
