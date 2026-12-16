"""Storage preview settings and estimates. No changes to records."""

DAYS_MIN = 0
DAYS_MAX = 36500
LIMIT_MIB_MIN = 1
LIMIT_MIB_MAX = 1048576

_BOUNDS = {
    "days": (DAYS_MIN, DAYS_MAX),
    "limit_mib": (LIMIT_MIB_MIN, LIMIT_MIB_MAX),
}


def _int_in(value, low, high):
    """Return True if value is a plain int (not bool) within [low, high]."""
    return type(value) is int and low <= value <= high


def valid(value):
    """Return True only for a dict with exactly days and limit_mib in range."""
    if type(value) is not dict:
        return False
    if set(value.keys()) != set(_BOUNDS):
        return False
    for key, (low, high) in _BOUNDS.items():
        if not _int_in(value[key], low, high):
            return False
    return True


def summary(rows, limit_bytes):
    """Summarize (source_bytes, compressed_bytes) pairs in a single pass.

    rows is a trusted iterable consumed once; limit_bytes is a positive int.
    """
    count = 0
    source_total = 0
    copy_total = 0
    for source_bytes, compressed_bytes in rows:
        count += 1
        source_total += source_bytes
        copy_total += compressed_bytes
    return {
        "count": count,
        "source_bytes": source_total,
        "copy_bytes": copy_total,
        "over_bytes": max(0, source_total - limit_bytes),
    }
