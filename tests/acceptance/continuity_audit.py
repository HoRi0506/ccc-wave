"""CCC orchestrator decision support."""


def complete(rows):
    """Return True iff every request's revision chain is complete.

    Each row is (request_id, revision, state). The rows must be nonempty and
    every state must be 'anchor' or 'verified'. Each request_id must start at
    revision 1 and increase by exactly 1. No row may follow a 'verified' row
    for the same id, and every id must end 'verified'. Rows for different ids
    may interleave. The input is not mutated.
    """
    if not rows:
        return False
    last_seen = {}
    for request_id, revision, state in rows:
        if state not in ('anchor', 'verified'):
            return False
        previous = last_seen.get(request_id)
        if previous is None:
            expected_revision = 1
        else:
            previous_revision, previous_state = previous
            if previous_state == 'verified':
                return False
            expected_revision = previous_revision + 1
        if revision != expected_revision:
            return False
        last_seen[request_id] = (revision, state)
    return all(state == 'verified' for _, state in last_seen.values())
