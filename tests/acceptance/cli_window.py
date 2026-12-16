"""CCC orchestrator decision support."""


def summarize(samples):
    """Summarize RSS bytes with floor means of the first and last quarters."""
    if not isinstance(samples, list) or not samples:
        raise ValueError("samples must be a nonempty list of positive integers")

    count = len(samples)
    window_size = max(1, count // 4)
    last_start = count - window_size
    peak = 0
    first_total = 0
    last_total = 0

    for index, sample in enumerate(samples):
        if type(sample) is not int or sample <= 0:
            raise ValueError("each sample must be a positive exact integer")
        if sample > peak:
            peak = sample
        if index < window_size:
            first_total += sample
        if index >= last_start:
            last_total += sample

    first_mean = first_total // window_size
    last_mean = last_total // window_size
    return {
        "count": count,
        "peak": peak,
        "first_mean": first_mean,
        "last_mean": last_mean,
        "delta": last_mean - first_mean,
    }
