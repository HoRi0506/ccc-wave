"""CCC orchestrator decision support."""


def ancestors(text):
    """Return a valid cgroup v2 path's relative ancestors, leaf to root."""
    if not isinstance(text, str):
        return []

    path = None
    for line in text.split("\n"):
        if line.startswith("0::"):
            if path is not None:
                return []
            path = line[3:]

    if path is None or not path.startswith("/") or len(path) > 4096:
        return []
    if "\x00" in path or "\\" in path:
        return []
    if path == "/":
        return [""]

    components = path[1:].split("/")
    if len(components) > 64:
        return []
    if any(component in ("", ".", "..") for component in components):
        return []

    return [
        "/".join(components[:depth])
        for depth in range(len(components), -1, -1)
    ]
