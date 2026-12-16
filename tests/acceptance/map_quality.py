"""CCC orchestrator decision support."""


def measure(pairs):
    """Aggregate path matches, extras, and misses using sets per query."""
    hits = 0
    extra = 0
    missed = 0
    for expected, selected in pairs:
        expected_paths = set(expected)
        selected_paths = set(selected)
        hits += len(expected_paths & selected_paths)
        extra += len(selected_paths - expected_paths)
        missed += len(expected_paths - selected_paths)
    return {"hits": hits, "extra": extra, "missed": missed}
