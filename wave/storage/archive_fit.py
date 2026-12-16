"""CCC local resource policy."""


def choose(rows, available):
    """Return indices of rows to copy within the available byte budget.

    Rows are (snapshot_id, compressed_bytes) pairs scanned in order. Only the
    first occurrence of each snapshot ID is considered, even when it is too
    large. Rows that do not fit in the remaining budget are skipped, so later
    smaller rows may still be chosen. Runs in O(n).
    """
    seen_ids = set()
    chosen = []
    remaining = available
    for index, (snapshot_id, size) in enumerate(rows):
        if snapshot_id in seen_ids:
            continue
        seen_ids.add(snapshot_id)
        if size <= remaining:
            chosen.append(index)
            remaining -= size
    return chosen
