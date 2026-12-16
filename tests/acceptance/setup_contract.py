"""CCC orchestrator decision support."""


def connected(events):
    """Check the required setup order for documentation regression tests."""
    if not events or events[0] != "scope":
        return False
    for required_step in ("scope", "dashboard", "sessions"):
        if events.count(required_step) != 1:
            return False

    dashboard_index = events.index("dashboard")
    sessions_index = events.index("sessions")
    if dashboard_index >= sessions_index:
        return False

    return not any(
        step in ("tools", "install") for step in events[:sessions_index]
    )
