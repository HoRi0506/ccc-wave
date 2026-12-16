"""CCC orchestrator decision support."""


def signals(kind, files, context):
    """Return ordered skill signals for a node kind, its files and context paths."""
    result = [kind]
    if context:
        result.append("context")
    if len(files) > 1:
        result.append("multi")
    mapping = len(files) + len(context) > 1
    if mapping:
        result.append("mapping")
        code_suffixes = (".py", ".rs", ".c", ".cpp", ".java")
        if any(path.endswith(code_suffixes) for path in list(files) + list(context)):
            result.append("navigation")
    if kind in ("tests", "repair"):
        result.append("evidence")
    return result
