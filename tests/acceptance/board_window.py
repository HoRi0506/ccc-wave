def trend(samples, width):
    """Summarize memory and storage trends.

    samples: list of (server RSS bytes, request directory bytes) pairs.
    width: window length.

    Return None if width <= 0 or there are fewer than 2 * width samples.
    Otherwise return a tuple of:
    (last window min RSS - first window min RSS,
     last storage - first storage,
     max RSS across all samples).
    Does not mutate samples.
    """
    if width <= 0 or len(samples) < 2 * width:
        return None
    first_window_min = min(rss for rss, _ in samples[:width])
    last_window_min = min(rss for rss, _ in samples[-width:])
    storage_change = samples[-1][1] - samples[0][1]
    peak_rss = max(rss for rss, _ in samples)
    return (last_window_min - first_window_min, storage_change, peak_rss)
