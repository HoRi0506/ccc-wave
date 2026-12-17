def action(state, has_session, attempted):
    """Choose the next connection action without executing it."""
    if not has_session:
        return "needs_session"
    if state == "connected":
        return "ready"
    if state in ("offline", "disconnected", "unknown") and not attempted:
        return "connect"
    return "needs_attention"
