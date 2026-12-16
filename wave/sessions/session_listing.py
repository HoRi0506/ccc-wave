"""Summarize session membership without exposing aliases."""

import re


_ERROR = "invalid input"
_ALIAS = re.compile(r"[0-9a-f]{16}")


def _is_alias(value):
    return isinstance(value, str) and _ALIAS.fullmatch(value) is not None


def summarize(snapshot, current):
    """Return counts and current membership, or raise ValueError."""
    if not isinstance(snapshot, dict) or not _is_alias(current):
        raise ValueError(_ERROR)

    sessions = snapshot.get("sessions")
    disconnected = snapshot.get("disconnected")
    for aliases in (sessions, disconnected):
        if not isinstance(aliases, list) or len(aliases) > 32:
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
