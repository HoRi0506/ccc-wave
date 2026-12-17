def select(records, keep, batch):
    """Return up to batch paths to rotate, in the original insertion order of records.

    The newest keep paths are excluded. Newest means highest in descending
    (timestamp, path) order. records is not mutated.
    """
    by_newest = sorted(records, key=lambda path: (records[path], path), reverse=True)
    protected = set(by_newest[:keep])
    candidates = [path for path in records if path not in protected]
    return candidates[:batch]
