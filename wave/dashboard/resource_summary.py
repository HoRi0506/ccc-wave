"""CCC orchestrator decision support."""

MAX_TREE_RSS_BYTES = 2**53 - 1
MAX_SAMPLE_COUNT = 2**31 - 1
BYTES_PER_MEBIBYTE = 1048576


def _is_bounded_positive_int(value, upper_limit):
    """Return True for an exact int in the inclusive range 1..upper_limit."""
    return type(value) is int and 1 <= value <= upper_limit


def summarize(sample):
    """Summarize [maximum_tree_rss_bytes, sample_count] as [ceil MiB, count].

    Return None unless sample is an exact list of two exact positive ints
    within the byte (2**53-1) and count (2**31-1) inclusive limits.
    """
    if type(sample) is not list or len(sample) != 2:
        return None
    maximum_tree_rss_bytes, sample_count = sample
    if not _is_bounded_positive_int(maximum_tree_rss_bytes, MAX_TREE_RSS_BYTES):
        return None
    if not _is_bounded_positive_int(sample_count, MAX_SAMPLE_COUNT):
        return None
    rounded_mebibytes = -(-maximum_tree_rss_bytes // BYTES_PER_MEBIBYTE)
    return [rounded_mebibytes, sample_count]
