def compare(a, b):
    """Return input savings, uncached savings, and cached change from a to b."""
    inputs_saved = a["inputs"] - b["inputs"]
    a_uncached = a["inputs"] - a["cached"]
    b_uncached = b["inputs"] - b["cached"]
    uncached_saved = a_uncached - b_uncached
    cached_changed = b["cached"] - a["cached"]
    return inputs_saved, uncached_saved, cached_changed
