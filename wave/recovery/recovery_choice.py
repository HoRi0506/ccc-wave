"""CCC orchestrator decision support."""


def choose(states):
    """Return the sole interrupted index when every other state is done."""
    if type(states) is not list:
        return None

    interrupted_index = None
    for index, state in enumerate(states):
        if type(state) is not str:
            return None
        if state == "interrupted":
            if interrupted_index is not None:
                return None
            interrupted_index = index
        elif state != "done":
            return None

    return interrupted_index
