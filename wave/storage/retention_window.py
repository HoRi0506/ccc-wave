"""CCC orchestrator decision support."""


def older(records, keep):
    """Return ids of records outside the newest ``keep``, oldest first.

    Records are (id, mtime) pairs ordered by mtime, ties broken by id
    ascending. The newest ``keep`` entries are excluded; ``keep`` of zero
    keeps none. The input is not mutated.
    """
    ordered = sorted(records, key=lambda record: (record[1], record[0]))
    cutoff = max(len(ordered) - keep, 0)
    return [record_id for record_id, _ in ordered[:cutoff]]
