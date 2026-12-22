"""Conservative import hints for flat Python files."""

import ast

import graph_policy


_UNSAFE_CALLS = frozenset(("__import__", "import_module", "exec", "eval"))


def imports(source, *, qualified=False):
    """Return sorted root modules, or None for uncertain imports."""
    if graph_policy.plain_python(source):
        return []
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return None

    modules = set()
    # ast.parse builds exact node types, so identity checks are sufficient.
    base, name, constant = ast.AST, ast.Name, ast.Constant
    attribute, call = ast.Attribute, ast.Call
    import_node, import_from = ast.Import, ast.ImportFrom
    # Appending while iterating visits nodes in the breadth-first ast.walk order.
    nodes = [tree]
    push = nodes.append
    for node in nodes:
        kind = type(node)
        # Names hold only a context child and constants hold no nodes at all.
        if kind is name or kind is constant:
            continue
        if kind is import_node:
            for alias in node.names:
                modules.add(alias.name.split(".", 1)[0])
                if qualified:
                    modules.add(alias.name)
            continue
        if kind is import_from:
            if node.level or any(alias.name == "*" for alias in node.names):
                return None
            if node.module is None:
                return None
            modules.add(node.module.split(".", 1)[0])
            if qualified:
                modules.add(node.module)
                modules.update(node.module+'.'+a.name for a in node.names)
            continue
        if kind is call:
            function = node.func
            function_kind = type(function)
            if function_kind is name:
                if function.id in _UNSAFE_CALLS:
                    return None
            elif function_kind is attribute and function.attr in _UNSAFE_CALLS:
                return None

        for field in node._fields:
            value = getattr(node, field, None)
            if isinstance(value, list):
                for child in value:
                    if isinstance(child, base):
                        push(child)
            elif isinstance(value, base):
                push(value)

    return sorted(modules)
