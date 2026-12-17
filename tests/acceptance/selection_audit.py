def missing(required, selected):
    """Return sorted unique required paths absent from selected (exact match)."""
    selected_paths = set(selected)
    return sorted({path for path in required if path not in selected_paths})
