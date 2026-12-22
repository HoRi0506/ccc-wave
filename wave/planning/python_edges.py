"""Conservative import hints for flat Python files."""

import ast
import re

import graph_policy


_UNSAFE_CALLS = frozenset(("__import__", "import_module", "exec", "eval"))
# Exact types that cannot lead to an import or call, plus common scalar fields.
_TERMINAL = frozenset((ast.Name, ast.Constant, ast.Load, ast.Store, ast.Del,
                       str, int, type(None)))
# One self-contained import line directly followed by a plain integer assignment.
_IMPORT_HEAD = re.compile(
    r"(?:import|from) [^\\\"'(\[{;#\r\n]*\n"
    r"(?=(?:[A-Z][A-Z0-9_]*|_[A-Za-z0-9_]+)[ \t]*=[ \t]*[0-9])")


def _relevant_source(source):
    """Drop a certified plain tail; an invalid import line still fails to parse."""
    if type(source) is str and 1024 <= len(source) <= 81920:
        head = _IMPORT_HEAD.match(source)
        if head and graph_policy.plain_python(source[head.end():]):
            return head.group()
    return source


def imports(source, *, qualified=False):
    """Return sorted root modules, or None for uncertain imports."""
    if graph_policy.plain_python(source):
        return []
    try:
        tree = ast.parse(_relevant_source(source))
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return None

    modules = set()
    base, call, terminal = ast.AST, ast.Call, _TERMINAL
    import_node, import_from = ast.Import, ast.ImportFrom
    # Appending while iterating visits the remaining nodes breadth-first.
    nodes = [tree]
    push = nodes.append
    for node in nodes:
        kind = type(node)
        if kind is import_node or kind is import_from:
            names = [alias.name for alias in node.names]
            if kind is import_from:
                module = node.module
                if node.level or module is None or "*" in names:
                    return None
                names = [module, *(f"{module}.{name}" for name in names)] if qualified else [module]
            modules.update(name.split(".", 1)[0] for name in names)
            if qualified:
                modules.update(names)
            continue
        if kind is call:
            function = node.func
            called = function.id if type(function) is ast.Name else getattr(function, "attr", None)
            if called in _UNSAFE_CALLS:
                return None

        for field in node._fields:
            value = getattr(node, field, None)
            value_kind = type(value)
            if value_kind is list:
                for child in value:
                    if type(child) not in terminal and isinstance(child, base):
                        push(child)
            elif value_kind not in terminal and isinstance(value, base):
                push(value)

    return sorted(modules)
