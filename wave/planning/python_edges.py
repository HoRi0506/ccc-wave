"""Conservative import hints for flat Python files."""

import ast

import graph_policy


def imports(source, *, qualified=False):
    """Return sorted root modules, or None for uncertain imports."""
    if graph_policy.plain_python(source):
        return []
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
                if qualified:
                    modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level or any(alias.name == "*" for alias in node.names):
                return None
            if node.module is None:
                return None
            modules.add(node.module.split(".", 1)[0])
            if qualified:
                modules.add(node.module)
                modules.update(node.module+'.'+a.name for a in node.names)
        elif isinstance(node, ast.Call):
            function = node.func
            if isinstance(function, ast.Name) and function.id in unsafe_calls:
                return None
            if isinstance(function, ast.Attribute) and function.attr in unsafe_calls:
                return None

    return sorted(modules)
