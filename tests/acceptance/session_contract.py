"""CCC orchestrator decision support.

Classify a dashboard session check into one of four labels:
'denied', 'unavailable', 'connected' or 'unconfirmed'.
Only a label is returned; raw inputs are never echoed or logged.
"""

DENIED_MARKER = "ccc-preview:dashboard-access-denied"


def _is_connected(sessions):
    """Return True only for an explicit, positive integer connection."""
    if not isinstance(sessions, dict):
        return False
    if sessions.get("current") != "connected":
        return False
    count = sessions.get("connected")
    return type(count) is int and count > 0


def classify(exit_code, stderr, sessions):
    """Map dashboard exit code, stderr and parsed csetup sessions to a label.

    Access denial in stderr wins over any (possibly stale) sessions data.
    A nonzero exit means unavailable. 'connected' requires exit zero,
    current == 'connected' and a positive int 'connected' value.
    Everything else is 'unconfirmed'.
    """
    if isinstance(stderr, str) and DENIED_MARKER in stderr:
        return "denied"
    if exit_code != 0:
        return "unavailable"
    if _is_connected(sessions):
        return "connected"
    return "unconfirmed"
