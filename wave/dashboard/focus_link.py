"""Dashboard conversation selection without credentials."""


def current():
    """Return a public link only for the current connected managed session."""
    unavailable = {"state": "unavailable"}
    try:
        import re
        import dashboard
        import presence
        import session_control

        viewer = dashboard.shared_viewer()
        if not isinstance(viewer, tuple) or len(viewer) != 2:
            return unavailable
        private_url, endpoint = viewer
        if not isinstance(private_url, str) or not isinstance(endpoint, str):
            return unavailable
        if not re.fullmatch(r"http://127\.0\.0\.1:49364/#[a-f0-9]{64}", private_url):
            return unavailable
        alias = presence.current_alias(endpoint)
        if not isinstance(alias, str) or not re.fullmatch(r"[a-f0-9]{16}", alias):
            return unavailable
        observed = session_control.observe(private_url, alias)
        if not isinstance(observed, dict) or observed.get("current") != "connected":
            return unavailable
        return {
            "state": "connected",
            "url": "http://127.0.0.1:49364/#session=" + alias,
        }
    except Exception:
        return unavailable
