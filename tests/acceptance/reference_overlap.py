"""CCC orchestrator decision support."""


def compare(expected, mapped, semantic):
    """Return sorted unique overlaps, misses, and extras for both systems."""
    expected_paths = set(expected)
    mapped_paths = set(mapped)
    result = {
        "map_hits": sorted(expected_paths & mapped_paths),
        "map_misses": sorted(expected_paths - mapped_paths),
        "map_extra": sorted(mapped_paths - expected_paths),
        "lsp_hits": None,
        "lsp_misses": None,
        "lsp_extra": None,
        "shared": None,
    }
    if semantic is not None:
        semantic_paths = set(semantic)
        result.update({
            "lsp_hits": sorted(expected_paths & semantic_paths),
            "lsp_misses": sorted(expected_paths - semantic_paths),
            "lsp_extra": sorted(semantic_paths - expected_paths),
            "shared": sorted(mapped_paths & semantic_paths),
        })
    return result
