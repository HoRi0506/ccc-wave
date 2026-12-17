try:
    from native_metrics import call as _native_call
except ImportError:
    _native_call = None


def action(state, has_session, attempted):
    """Choose the next connection action without executing it."""
    if (
        _native_call is not None
        and type(state) is str
        and type(has_session) is bool
        and type(attempted) is bool
    ):
        native_state = 0
        if state == "connected":
            native_state = 1
        elif state in ("offline", "disconnected", "unknown"):
            native_state = 2
        try:
            code = _native_call(
                "ccc_connection", native_state, int(has_session), int(attempted)
            )
        except Exception:
            code = None
        if type(code) is int and 0 <= code <= 3:
            return ("needs_session", "ready", "connect", "needs_attention")[code]
    if not has_session:
        return "needs_session"
    if state == "connected":
        return "ready"
    if state in ("offline", "disconnected", "unknown") and not attempted:
        return "connect"
    return "needs_attention"
