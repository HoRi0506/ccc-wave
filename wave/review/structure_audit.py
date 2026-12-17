"""Static Python review for declared inputs."""

import ast
import re

MAX_FILE_LINES = 250
MAX_FUNCTION_LINES = 60
_NEWLINE = re.compile(r"\r\n|\r|\n")


def _count_lines(text):
    if not text:
        return 0
    parts = _NEWLINE.split(text)
    if parts[-1] == "":
        parts.pop()
    return len(parts)


def _parse(text):
    try:
        return ast.parse(_NEWLINE.sub("\n", text))
    except (SyntaxError, ValueError, RecursionError, MemoryError, TypeError):
        return None


def _module_parts(path):
    parts = path.replace("\\", "/").split("/")
    leaf = parts[-1][:-3]
    if leaf == "__init__":
        return parts[:-1], True
    return parts[:-1] + [leaf], False


def _module_map(files):
    modules = {}
    inits = set()
    for path in sorted(files):
        parts, is_init = _module_parts(path)
        if not parts:
            continue
        name = ".".join(parts)
        if is_init:
            modules[name] = path
            inits.add(name)
        elif name not in inits:
            modules[name] = path
    return modules


def _with_ancestors(parts):
    return [".".join(parts[:i]) for i in range(1, len(parts) + 1)]


def _import_targets(path, tree):
    parts, is_init = _module_parts(path)
    package = parts if is_init else parts[:-1]
    names = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.extend(_with_ancestors(alias.name.split(".")))
        elif isinstance(node, ast.ImportFrom):
            level = node.level or 0
            if level:
                if len(package) < level:
                    continue
                base = package[:len(package) - level + 1]
            else:
                base = []
            if node.module:
                base = base + node.module.split(".")
            if not base:
                continue
            names.extend(_with_ancestors(base))
            for alias in node.names:
                if alias.name != "*":
                    names.append(".".join(base + [alias.name]))
    return names


def _graph(files, trees):
    modules = _module_map(files)
    graph = {path: set() for path in files}
    for path in files:
        tree = trees.get(path)
        if tree is None:
            continue
        for name in _import_targets(path, tree):
            target = modules.get(name)
            if target is not None and target != path:
                graph[path].add(target)
    return graph


def _cycles(graph):
    index = {}
    low = {}
    stack = []
    on_stack = set()
    result = []
    counter = [0]

    def visit(node):
        index[node] = low[node] = counter[0]
        counter[0] += 1
        stack.append(node)
        on_stack.add(node)
        for nxt in sorted(graph[node]):
            if nxt not in index:
                visit(nxt)
                low[node] = min(low[node], low[nxt])
            elif nxt in on_stack:
                low[node] = min(low[node], index[nxt])
        if low[node] == index[node]:
            comp = []
            while True:
                item = stack.pop()
                on_stack.discard(item)
                comp.append(item)
                if item == node:
                    break
            if len(comp) > 1:
                result.append(frozenset(comp))

    for node in sorted(graph):
        if node not in index:
            visit(node)
    return result


def _large_functions(path, tree):
    found = []
    pending = [(tree, "")]
    while pending:
        node, prefix = pending.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = prefix + child.name
                end = getattr(child, "end_lineno", None) or child.lineno
                if end - child.lineno + 1 > MAX_FUNCTION_LINES:
                    found.append(path + ":" + name)
                pending.append((child, name + "."))
            elif isinstance(child, ast.ClassDef):
                pending.append((child, prefix + child.name + "."))
            else:
                pending.append((child, prefix))
    return found


def _python_files(mapping):
    return {path: text for path, text in mapping.items()
            if isinstance(path, str) and path.endswith(".py")
            and isinstance(text, str)}


def _trees(files):
    return {path: _parse(text) for path, text in files.items()}


def evaluate(originals, changes):
    """Return a structural review of changes overlaid on originals."""
    originals = dict(originals or {})
    changes = dict(changes or {})
    after = dict(originals)
    for path, text in changes.items():
        if text is None:
            after.pop(path, None)
        else:
            after[path] = text
    before_files = _python_files(originals)
    after_files = _python_files(after)
    before_trees = _trees(before_files)
    after_trees = _trees(after_files)
    changed = sorted(p for p in _python_files(changes) if p in after_files)

    large_files = [p for p in changed
                   if _count_lines(after_files[p]) > MAX_FILE_LINES]
    large_functions = []
    for path in changed:
        tree = after_trees.get(path)
        if tree is not None:
            large_functions.extend(_large_functions(path, tree))

    old = set(_cycles(_graph(before_files, before_trees)))
    new = [sorted(c) for c in _cycles(_graph(after_files, after_trees))
           if c not in old]
    unparsed = sorted(p for p, t in after_trees.items() if t is None)
    return {
        "large_files": large_files,
        "large_functions": sorted(large_functions),
        "new_cycles": sorted(new),
        "unparsed": unparsed,
    }
