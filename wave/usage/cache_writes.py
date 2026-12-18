"""CCC orchestrator decision support."""

try:
    from . import native_metrics as _ccc_native
except Exception:
    try:
        import native_metrics as _ccc_native
    except Exception:
        _ccc_native = None

try:
    from . import usage_totals as _usage_totals
except Exception:
    try:
        import usage_totals as _usage_totals
    except Exception:
        _usage_totals = None

_LIMIT = 10**12
_FIELDS = ("input", "cached", "cache_write")
_CHUNK_SIZE = 256


if _usage_totals is not None:
    _is_count = _usage_totals._valid
else:
    def _is_count(value):
        """Return True when value is an exact int in 0..10**12."""
        return type(value) is int and 0 <= value <= _LIMIT


def _native_ready():
    return _usage_totals is not None and _usage_totals._native_ready(_ccc_native)


def _plain_rows(samples):
    return _usage_totals is not None and _usage_totals._plain_rows(samples)


def _native_write_sum(samples):
    """Return a 1-tuple with the native total (None if invalid), or None."""
    try:
        rows = _usage_totals._native_rows(
            samples, cache_write=True, native=_ccc_native
        )
        return _usage_totals._native_sums(rows, (3,), native=_ccc_native)
    except Exception:
        return None


def _native_write_chunks(samples):
    """Sum bounded slices, preserving unknown and unavailable results."""
    total = 0
    try:
        for start in range(0, len(samples), _CHUNK_SIZE):
            partial = _native_write_sum(samples[start:start + _CHUNK_SIZE])
            if type(partial) is not tuple or len(partial) != 1:
                return None
            count = partial[0]
            if count is None:
                return (None,)
            if not _is_count(count):
                return None
            merged = _ccc_native.call("ccc_merge_count", total, count)
            if type(merged) is not int or not -1 <= merged <= _LIMIT:
                return None
            if merged == -1:
                return (None,)
            total = merged
    except Exception:
        return None
    return (total,)


def write_total(samples):
    """Return the total cache_write across samples, or None if unknown.

    samples must be an exact non-empty list of exact dicts. Each dict needs
    exact int input, cached and cache_write in 0..10**12, with
    cached + cache_write <= input. Extra keys are ignored and nothing is
    mutated. Returns None for missing, invalid or empty input, or when the
    total exceeds 10**12. Zero means a measured zero.
    """
    if _native_ready() and _plain_rows(samples):
        if len(samples) > _CHUNK_SIZE:
            native = _native_write_chunks(samples)
        else:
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
