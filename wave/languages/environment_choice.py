"""CCC orchestrator decision support."""


def choose(states, uv):
    """Advise which environment and method to use without side effects."""
    if states[".venv"] == "unsafe" or states["venv"] == "unsafe":
        return None
    if states[".venv"] == "valid":
        return (".venv", "reuse")
    if states["venv"] == "valid":
        return ("venv", "reuse")
    return (".venv", "uv" if uv else "venv")
