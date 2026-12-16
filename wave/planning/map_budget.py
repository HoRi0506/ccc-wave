"""Advisory budget ranking for CCC orchestration."""


def rank(graph, roots, sizes, budget):
    """Return roots followed by affordable reachable nodes in breadth-first order."""
    result = list(roots)
    remaining = budget - sum(sizes[root] for root in roots)
    if remaining < 0:
        return result

    seen = set(roots)
    queue = list(roots)
    cursor = 0
    while cursor < len(queue):
        node = queue[cursor]
        cursor += 1
        for dependency in graph[node]:
            if dependency not in graph or dependency in seen:
                continue
            seen.add(dependency)
            queue.append(dependency)
            size = sizes[dependency]
            if size <= remaining:
                result.append(dependency)
                remaining -= size
    return result
