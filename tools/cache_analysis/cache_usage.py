# CCC cache analysis
"""Cache usage summary helpers (pure functions, Python 3.9 stdlib only)."""


def summarize(rows):
    """Summarize cache usage rows.

    Each row is a triple (total input including cache, cache reads, output)
    of nonnegative ints with cached <= total input. Returns a dict with the
    summed ``input``, ``cached`` and ``output`` counts, plus ``hit``: the
    ratio of summed cached to summed input, or None when summed input is 0.
    """
    total_input = 0
    total_cached = 0
    total_output = 0
    for total, cached, output in rows:
        total_input += total
        total_cached += cached
        total_output += output
    hit = None if total_input == 0 else total_cached / total_input
    return {
        "input": total_input,
        "cached": total_cached,
        "output": total_output,
        "hit": hit,
    }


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
