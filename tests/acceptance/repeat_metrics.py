"""CCC orchestrator decision support.

Pure helper that summarizes per-call sample tuples for a test report.
"""


def summarize(samples):
    """Summarize (total_input, cached, peak_rss_bytes, survivors) samples.

    Counts and sums are reported as given; peak is the largest known
    peak_rss_bytes (None entries are counted as missing). hit is the cached
    share of inputs as a percentage rounded to 2 places, or None when the
    input total is zero. The input is not mutated. Raises ValueError when
    samples is empty.
    """
    if not samples:
        raise ValueError("samples must be nonempty")

    total_inputs = 0
    total_cached = 0
    total_survivors = 0
    known_peaks = []
    missing_peaks = 0

    for total_input, cached, peak_rss_bytes, survivors in samples:
        total_inputs += total_input
        total_cached += cached
        total_survivors += survivors
        if peak_rss_bytes is None:
            missing_peaks += 1
        else:
            known_peaks.append(peak_rss_bytes)

    hit = round(100 * total_cached / total_inputs, 2) if total_inputs else None
    peak = max(known_peaks) if known_peaks else None

    return dict(
        calls=len(samples),
        inputs=total_inputs,
        cached=total_cached,
        hit=hit,
        peak=peak,
        missing=missing_peaks,
        survivors=total_survivors,
    )
