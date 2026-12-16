"""CCC orchestrator decision support."""


def missing(output: str) -> list[str]:
    """Return missing, duplicate, or non-OK labels in contract order."""
    labels = (
        "preview script", "orchestrator", "dashboard", "python3", "codex", "claude"
    )
    lines = output.splitlines()
    result = []
    for label in labels:
        prefix = label + ":"
        values = [
            line[len(prefix):].strip()
            for line in lines
            if line.startswith(prefix)
        ]
        if len(values) != 1:
            result.append(label)
            continue
        value = values[0]
        if value != "OK" and not value.startswith("OK "):
            result.append(label)
    return result
