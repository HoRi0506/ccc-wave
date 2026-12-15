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
