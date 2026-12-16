"""CCC orchestrator decision support: archive copy totals."""


def totals(rows):
    """Summarize archive rows without mutating them.

    Counts every state. Sums source_bytes and archive_bytes (as added_bytes)
    for copied rows, archive_bytes (as existing_bytes) for exists rows.
    reclaimed_bytes is always 0 because nothing is deleted.
    """
    states = {}
    source_bytes = 0
    added_bytes = 0
    existing_bytes = 0
    for row in rows:
        state = row["state"]
        states[state] = states.get(state, 0) + 1
        if state == "copied":
            source_bytes += row["source_bytes"]
            added_bytes += row["archive_bytes"]
        elif state == "exists":
            existing_bytes += row["archive_bytes"]
    return {
        "states": states,
        "source_bytes": source_bytes,
        "added_bytes": added_bytes,
        "existing_bytes": existing_bytes,
        "reclaimed_bytes": 0,
    }
