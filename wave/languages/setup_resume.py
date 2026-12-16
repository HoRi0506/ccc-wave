"""CCC orchestrator decision support."""


def decide(stage, owned, valid, busy):
    """Return setup advice for the host to validate and approve."""
    if busy or not owned or stage not in ("env", "node", "package"):
        return "hold"
    if valid:
        return "verify"
    if stage == "package":
        return "retry"
    return "preserve"
