"""CCC orchestrator decision support.

Suggests the modules reachable from the given roots. This is a pure
planning suggestion and never authorizes access to any file.
"""


def select(graph, roots):
    """Return sorted names reachable from roots, including the roots.

    graph maps module names to lists of imported names, or None when the
    imports are uncertain. Names missing from graph are external and are
    ignored. If any reachable module is None, all graph keys are returned.
    The inputs are never mutated.
    """
    reached = set()
    pending = list(roots)
    while pending:
        name = pending.pop()
        if name in reached or name not in graph:
            continue
        reached.add(name)
        imports = graph[name]
        if imports is None:
            return sorted(graph)
        pending.extend(imports)
    return sorted(reached)
