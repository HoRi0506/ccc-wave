"""Summarize session membership without exposing aliases.

Exact builtin inputs use the optional native export ccc_session_listing.
A native candidate is accepted after a combined uniqueness check and an
independent membership check. Other inputs and missing, invalid or
inconsistent native responses use the original Python validation.
"""

import re

try:
    import native_metrics
except Exception:  # pragma: no cover - flat sibling unavailable
    native_metrics = None


_ERROR = "invalid input"
_ALIAS = re.compile(r"[0-9a-f]{16}")
_LIST_LIMIT = 32
_ALIAS_BYTES = 16
_SYMBOL = "ccc_session_listing"
_MEMBERSHIP = {0: "unknown", 1: "connected", 2: "disconnected"}


def _is_alias(value):
    return isinstance(value, str) and _ALIAS.fullmatch(value) is not None


def _packable(aliases):
    """Exact builtin list of exact builtin str aliases, at most 32 elements."""
    if type(aliases) is not list or len(aliases) > _LIST_LIMIT:
        return False
    return all(
        type(alias) is str and _ALIAS.fullmatch(alias) is not None
        for alias in aliases
    )


def _native_function():
    if native_metrics is None:
        return None
    try:
        functions = native_metrics._load()
    except Exception:
        return None
    if type(functions) is not dict:
        return None
    return functions.get(_SYMBOL)


def _native_membership(snapshot, current):
    """Return the native membership candidate, or None to use Python only."""
    if type(snapshot) is not dict or type(current) is not str:
        return None
    if _ALIAS.fullmatch(current) is None:
        return None
    sessions = snapshot.get("sessions")
    disconnected = snapshot.get("disconnected")
    if not (_packable(sessions) and _packable(disconnected)):
        return None
    function = _native_function()
    if function is None:
        return None
    aliases = [current, *sessions, *disconnected]
    payload = b"".join(alias.encode("ascii") for alias in aliases)
    byte_len = _ALIAS_BYTES * len(aliases)
    if len(payload) != byte_len:
        return None
    try:
        code = function(payload, byte_len, len(sessions), len(disconnected))
    except Exception:
        return None
    if type(code) is not int:
        return None
    return _MEMBERSHIP.get(code)


def _python_summary(snapshot, current):
    """Original validation and membership; raises ValueError on bad input."""
    sessions = snapshot.get("sessions")
    disconnected = snapshot.get("disconnected")
    for aliases in (sessions, disconnected):
        if not isinstance(aliases, list) or len(aliases) > _LIST_LIMIT:
            raise ValueError(_ERROR)
        if not all(_is_alias(alias) for alias in aliases):
            raise ValueError(_ERROR)
        if len(set(aliases)) != len(aliases):
            raise ValueError(_ERROR)

    if set(sessions).intersection(disconnected):
        raise ValueError(_ERROR)

    membership = "unknown"
    if current in sessions:
        membership = "connected"
    elif current in disconnected:
        membership = "disconnected"
    return {
        "connected": len(sessions),
        "disconnected": len(disconnected),
        "current": membership,
    }


def summarize(snapshot, current):
    """Return counts and current membership, or raise ValueError."""
    if not isinstance(snapshot, dict):
        raise ValueError(_ERROR)
    candidate = _native_membership(snapshot, current)
    if candidate is not None:
        # Packing checked exact builtin types, limits and each alias format.
        sessions = snapshot["sessions"]
        disconnected = snapshot["disconnected"]
        listed = sessions + disconnected
        # The current lookup key is excluded from duplicate detection.
        if len(set(listed)) == len(listed):
            membership = "unknown"
            if current in sessions:
                membership = "connected"
            elif current in disconnected:
                membership = "disconnected"
            if candidate == membership:
                return {
                    "connected": len(sessions),
                    "disconnected": len(disconnected),
                    "current": membership,
                }
    # Preserve the original validation order and exceptions on every fallback,
    # including subclasses and wrong in-range native membership responses.
    if not _is_alias(current):
        raise ValueError(_ERROR)
    return _python_summary(snapshot, current)
