"""CCC orchestrator decision support."""


def failures(rows, required):
    """Return sorted unique required languages with missing or failing rows."""
    failed = []
    empty_fields = (
        "map_misses", "map_extra", "lsp_misses", "lsp_extra", "unavailable"
    )
    for language in sorted(set(required)):
        row = rows.get(language)
        if not isinstance(row, dict):
            failed.append(language)
            continue

        map_hits = row.get("map_hits")
        lsp_hits = row.get("lsp_hits")
        if not (
            isinstance(map_hits, list)
            and map_hits
            and isinstance(lsp_hits, list)
            and all(isinstance(hit, str) for hit in map_hits)
            and all(isinstance(hit, str) for hit in lsp_hits)
            and set(map_hits) == set(lsp_hits)
        ):
            failed.append(language)
            continue

        if not all(
            isinstance(row.get(field), list) and not row.get(field)
            for field in empty_fields
        ):
            failed.append(language)
    return failed
