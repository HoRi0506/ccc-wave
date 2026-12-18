# CCC cache analysis
"""Cache usage summary helpers (Python 3.9 stdlib, optional native metrics)."""

try:
    import native_metrics
except Exception:
    native_metrics = None


_MAX_COUNT = 10**12
_BATCH_SIZE = 256


def _summary(total_input, total_cached, total_output):
    hit = None if total_input == 0 else total_cached / total_input
    return {
        "input": total_input,
        "cached": total_cached,
        "output": total_output,
        "hit": hit,
    }


def _python_totals(rows):
    total_input = 0
    total_cached = 0
    total_output = 0
    for total, cached, output in rows:
        total_input += total
        total_cached += cached
        total_output += output
    return total_input, total_cached, total_output


def _safe_row(total, cached, output):
    return (
        type(total) is int
        and type(cached) is int
        and type(output) is int
        and 0 <= cached <= total <= _MAX_COUNT
        and 0 <= output <= _MAX_COUNT
    )


def _sum_batch(rows, adapter):
    """Sum encoded rows, replaying this batch in Python on native failure."""
    try:
        result = adapter(rows, (0, 2, 1))
        if (
            type(result) is tuple
            and len(result) == 3
            and all(type(value) is int and 0 <= value <= _MAX_COUNT
                    for value in result)
            and result[1] <= result[0]
        ):
            return result
    except Exception:
        pass
    total_input = 0
    total_cached = 0
    total_output = 0
    for total, output, cached, sentinel in rows:
        total_input += total
        total_cached += cached
        total_output += output
    return total_input, total_cached, total_output


def summarize(rows):
    """Summarize (total input including cache, cache reads, output) rows.

    Return summed ``input``, ``cached`` and ``output`` counts and ``hit``:
    cached / input, or None for zero input. Optional native metrics batches
    bounded exact integers; all other arithmetic retains Python semantics.
    """
    try:
        adapter = native_metrics.sum_columns
    except Exception:
        adapter = None
    if not callable(adapter):
        return _summary(*_python_totals(rows))

    total_input = 0
    total_cached = 0
    total_output = 0
    batch = []
    batching = True
    for total, cached, output in rows:
        if batching and _safe_row(total, cached, output):
            batch.append((total, output, cached, -2))
            if len(batch) == _BATCH_SIZE:
                partial = _sum_batch(batch, adapter)
                total_input += partial[0]
                total_cached += partial[1]
                total_output += partial[2]
                batch = []
            continue
        if batch:
            partial = _sum_batch(batch, adapter)
            total_input += partial[0]
            total_cached += partial[1]
            total_output += partial[2]
            batch = []
        total_input += total
        total_cached += cached
        total_output += output
        # Once arithmetic produces non-integers, preserve per-row addition
        # order, including floating-point rounding and custom operations.
        batching = batching and all(
            type(value) is int
            for value in (total_input, total_cached, total_output)
        )
    if batch:
        partial = _sum_batch(batch, adapter)
        total_input += partial[0]
        total_cached += partial[1]
        total_output += partial[2]
    return _summary(total_input, total_cached, total_output)


def _count(value):
    """Return True when value is an exact nonnegative int (bool rejected)."""
    return type(value) is int and value >= 0


def valid(usage):
    """Return True when usage is a well-formed cache usage dict.

    ``usage`` must be a dict whose ``input``, ``cached`` and ``output`` keys
    hold exact nonnegative ints (bool is rejected). ``cache_write`` is
    optional; when present and not None it must pass the same check. The
    cache reads plus cache writes (missing or None counts as 0) must not
    exceed ``input``. Other keys are allowed and ignored.
    """
    if not isinstance(usage, dict):
        return False
    for key in ("input", "cached", "output"):
        if key not in usage or not _count(usage[key]):
            return False
    write = usage.get("cache_write")
    if write is not None and not _count(write):
        return False
    return usage["cached"] + (write or 0) <= usage["input"]
