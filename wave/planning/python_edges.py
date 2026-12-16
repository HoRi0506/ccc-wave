"""Conservative import hints for flat Python files."""

import ast


def imports(source):
    """Return sorted root modules, or None for uncertain imports."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return None

    modules = set()
    unsafe_calls = {"__import__", "import_module", "exec", "eval"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name.split(".", 1)[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level or any(alias.name == "*" for alias in node.names):
                return None
            if node.module is None:
                return None
            modules.add(node.module.split(".", 1)[0])
        elif isinstance(node, ast.Call):
            function = node.func
            if isinstance(function, ast.Name) and function.id in unsafe_calls:
                return None
            if isinstance(function, ast.Attribute) and function.attr in unsafe_calls:
                return None

    return sorted(modules)
