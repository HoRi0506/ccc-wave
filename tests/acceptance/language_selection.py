"""CCC orchestrator decision support."""


def score(files, selected, needed):
    """Return UTF-8 byte totals for all and selected files, plus needed paths not selected.

    Each path is counted once; inputs are not mutated.
    """
    def byte_count(paths):
        return sum(len(files[path].encode("utf-8")) for path in paths)

    selected_paths = set(selected)
    return {
        "total": byte_count(files),
        "retained": byte_count(selected_paths),
        "missing": sorted(set(needed) - selected_paths),
    }
