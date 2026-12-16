"""CCC orchestrator decision support: summarize resource samples for a test report."""


def summarize(samples):
    """Summarize (rss_bytes, disk_bytes) samples from one process and folder.

    Returns a dict with the sample count, peak RSS, RSS change (last minus
    first), disk change (last minus first) and peak disk usage. The input is
    not modified. Raises ValueError if samples is empty.
    """
    if not samples:
        raise ValueError("samples must not be empty")
    rss_values = [rss for rss, _ in samples]
    disk_values = [disk for _, disk in samples]
    return {
        "samples": len(samples),
        "rss_peak": max(rss_values),
        "rss_delta": rss_values[-1] - rss_values[0],
        "disk_delta": disk_values[-1] - disk_values[0],
        "disk_peak": max(disk_values),
    }
