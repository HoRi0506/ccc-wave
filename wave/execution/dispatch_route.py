"""CCC orchestrator decision support."""


def next_command(revision, lanes, workbench):
    """Return routing advice for an approved run, not execution authority."""
    if (
        type(revision) is not int
        or type(lanes) is not int
        or type(workbench) is not bool
    ):
        return None
    if not (1 <= revision <= 255 and 1 <= lanes <= 8):
        return None
    if revision == 1 and lanes >= 2 and not workbench:
        return "watch-go"
    return "go"
