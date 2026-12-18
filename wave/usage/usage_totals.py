"""Aggregate normalized per-call usage samples into totals."""

try:
    from . import native_metrics as _ccc_native
except Exception:
    try:
        import native_metrics as _ccc_native
    except Exception:
        _ccc_native = None

LIMIT = 10 ** 12
FIELDS = ("input", "output", "cached")
_DEFAULT_NATIVE = object()


def _valid(value):
    return type(value) is int and 0 <= value <= LIMIT


def _native_ready(native=_DEFAULT_NATIVE):
    if native is _DEFAULT_NATIVE:
        native = _ccc_native
    try:
        return native is not None and native.available()
    except Exception:
        return False


def _plain_dict(value):
    return type(value) is dict and all(type(key) is str for key in value)


def _plain_rows(samples):
    return type(samples) is list and bool(samples) and all(
        _plain_dict(sample) for sample in samples
    )


def _native_rows(samples, *, output=False, cache_write=False,
                 native=_DEFAULT_NATIVE):
    if native is _DEFAULT_NATIVE:
        native = _ccc_native
    count = native.count
    return [
        (count(sample.get("input")),
         count(sample.get("output")) if output else -1,
         count(sample.get("cached")),
         count(sample.get("cache_write")) if cache_write else -2)
        for sample in samples
    ]


def _native_sums(rows, fields, native=_DEFAULT_NATIVE):
    if native is _DEFAULT_NATIVE:
        native = _ccc_native
    try:
        sums = native.sum_columns(rows, fields)
        if sums is None or len(sums) != len(fields):
            return None
        return tuple(
            value if type(value) is int and 0 <= value <= LIMIT else None
            for value in sums
        )
    except Exception:
        return None


def _with_hit(result, *, use_native=True):
    result["hit"] = None
    inp, cached = result["input"], result["cached"]
    if inp is not None and cached is not None and inp > 0:
        if use_native and _valid_pair(inp, cached):
            try:
                scaled = _ccc_native.call("ccc_hit", inp, cached, 1)
            except Exception:
                scaled = None
            if type(scaled) is int and 0 <= scaled <= 1000:
                result["hit"] = scaled / 10
                return result
        result["hit"] = round(100 * cached / inp, 1)
    return result


def _native_totals(samples):
    try:
        rows = _native_rows(samples, output=True)
        sums = _native_sums(rows, (0, 1, 2))
    except Exception:
        return None
    if sums is None:
        return None
    return _with_hit(dict(zip(FIELDS, sums)))


def _native_chunk_totals(samples):
    merged = [0, 0, 0]
    try:
        for start in range(0, len(samples), 256):
            rows = _native_rows(samples[start:start + 256], output=True)
            sums = _native_sums(rows, (0, 1, 2))
            if sums is None:
                return None
            for field, partial in enumerate(sums):
                value = _ccc_native.call(
                    "ccc_merge_count",
                    -1 if merged[field] is None else merged[field],
                    -1 if partial is None else partial)
                if type(value) is not int or not -1 <= value <= LIMIT:
                    return None
                merged[field] = None if value == -1 else value
        return _with_hit(dict(zip(FIELDS, merged)))
    except Exception:
        return None


def totals(samples):
    """Return {input, output, cached, hit} aggregated over samples.

    A field total is None unless samples is a non-empty list in which every
    sample is a dict holding an exact int (not bool) in 0..10**12 for that
    field and the total does not exceed 10**12. The cached total is also None
    if any sample with valid input and cached reports cached > input. The hit
    value is the cached percentage of input, rounded to 1 decimal place. It
    requires both totals and input > 0.
    """
    if _native_ready() and _plain_rows(samples):
        result = (_native_chunk_totals(samples) if len(samples) > 256
                  else _native_totals(samples))
        if result is not None:
            return result
    return _python_totals(samples)


def _python_totals(samples):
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
    return _with_hit(result, use_native=False)


def _valid_pair(inp, cached):
    return _valid(inp) and _valid(cached) and cached <= inp


def _native_add_usage(previous, sample):
    try:
        count = _ccc_native.count
        if previous is None:
            prev_input, prev_cached = 0, 0
        else:
            prev_input, prev_cached = count(previous[0]), count(previous[1])
        rows = [(prev_input, -1, prev_cached, -2)]
        rows.extend(_native_rows([sample]))
        sums = _native_sums(rows, (0, 2))
    except Exception:
        return None
    if sums is None:
        return None
    if sums[0] is None or sums[1] is None:
        return [None, None]
    return [sums[0], sums[1]]


def add_usage(previous, sample):
    """Return a new [total_input, total_cached] list.

    previous is None (treated as zero totals) or a list of two exact ints
    (not bool) in 0..LIMIT with cached <= input. sample is a dict holding
    input and cached under the same rules; extra keys are ignored. Any
    invalid, missing or unknown value, or a sum above LIMIT, yields
    [None, None].
    """
    plain_previous = previous is None or (
        type(previous) is list and len(previous) == 2
    )
    if _native_ready() and plain_previous and _plain_dict(sample):
        result = _native_add_usage(previous, sample)
        if result is not None:
            return result
    return _python_add_usage(previous, sample)


def _python_add_usage(previous, sample):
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
