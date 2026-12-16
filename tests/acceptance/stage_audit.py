"""CCC orchestrator decision support."""


def valid(stages):
    """Return whether the two-lane happy-path stage order is valid."""
    if len(stages) != 7 or stages[0] != ('odyssey', 0):
        return False
    if set(stages[5:]) != {('final', 1), ('final', 2)}:
        return False

    middle = stages[1:5]
    expected = {('work', 1), ('review', 1), ('work', 2), ('review', 2)}
    if set(middle) != expected:
        return False
    return all(
        middle.index(('work', lane)) < middle.index(('review', lane))
        for lane in (1, 2)
    )
