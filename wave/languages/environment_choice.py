"""CCC orchestrator decision support."""

_STATE_CODES = {"absent": 0, "valid": 1, "unsafe": 2}
_RESULTS = {
    0: None,
    1: (".venv", "reuse"),
    2: ("venv", "reuse"),
    3: (".venv", "uv"),
    4: (".venv", "venv"),
}
_MISSING = object()


def _native_call():
    """Return the optional native call function, or None if unavailable."""
    try:
        from native_metrics import call
    except Exception:
        return None
    return call if callable(call) else None


def _state_code(states, key):
    """Return the native code for a known exact-str state, else None."""
    if key not in states:
        return None
    value = states[key]
    if type(value) is not str:
        return None
    return _STATE_CODES.get(value)


def _choose_native(states, uv):
    """Return the native advice, or _MISSING to request the Python path."""
    if type(states) is not dict or type(uv) is not bool:
        return _MISSING
    if any(type(key) is not str for key in states):
        return _MISSING
    dot = _state_code(states, ".venv")
    plain = _state_code(states, "venv")
    if dot is None or plain is None:
        return _MISSING
    call = _native_call()
    if call is None:
        return _MISSING
    try:
        result = call("ccc_env", dot, plain, int(uv))
    except Exception:
        return _MISSING
    if type(result) is not int or result not in _RESULTS:
        return _MISSING
    return _RESULTS[result]


def _choose_python(states, uv):
    """Original Python decision logic."""
    if states[".venv"] == "unsafe" or states["venv"] == "unsafe":
        return None
    if states[".venv"] == "valid":
        return (".venv", "reuse")
    if states["venv"] == "valid":
        return ("venv", "reuse")
    return (".venv", "uv" if uv else "venv")


def choose(states, uv):
    """Advise which environment and method to use without side effects."""
    advice = _choose_native(states, uv)
    if advice is _MISSING:
        return _choose_python(states, uv)
    return advice
