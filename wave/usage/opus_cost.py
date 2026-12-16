# CCC cost preview


def estimate(total, cached, output, written):
    """Return reference API cost in tenths of a micro USD, or None.

    Total input includes cached tokens and tokens written to the cache.
    Cache writes use the reference 5-minute rate.
    """
    for count in (total, cached, output, written):
        if type(count) is not int or not 0 <= count <= 1000000000:
            return None
    if cached + written > total:
        return None
    return (
        40 * (total - cached - written)
        + 2 * cached
        + 50 * written
        + 200 * output
    )
