"""CCC orchestrator decision support."""

_STAGE_CODES = {"env": 1, "node": 2, "package": 3}
_RESULTS = {0: "hold", 1: "verify", 2: "retry", 3: "preserve"}


def _native_call():
    """Return the optional native call function, or None if unavailable."""
    try:
        from native_metrics import call
    except Exception:
        return None
    return call if callable(call) else None


def _decide_native(stage, owned, valid, busy):
    """Return native advice, or None to request the Python path."""
    if type(stage) is not str:
        return None
    if not all(type(flag) is bool for flag in (owned, valid, busy)):
        return None
    call = _native_call()
    if call is None:
        return None
    code = _STAGE_CODES.get(stage, 0)
    try:
        result = call("ccc_resume", code, int(owned), int(valid), int(busy))
    except Exception:
        return None
    if type(result) is not int or result not in _RESULTS:
        return None
    return _RESULTS[result]


def _decide_python(stage, owned, valid, busy):
    """Original Python decision logic."""
    if busy or not owned or stage not in ("env", "node", "package"):
        return "hold"
    if valid:
        return "verify"
    if stage == "package":
        return "retry"
    return "preserve"


def decide(stage, owned, valid, busy):
    """Return setup advice for the host to validate and approve."""
    advice = _decide_native(stage, owned, valid, busy)
    if advice is None:
        return _decide_python(stage, owned, valid, busy)
    return advice
