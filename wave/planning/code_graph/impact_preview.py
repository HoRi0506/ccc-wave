"""Bounded impact preview with independently verified optional native results."""
from collections import deque


_FIELDS = (
    'direct_dependencies', 'indirect_dependencies',
    'direct_dependents', 'indirect_dependents',
)


def _closure(graph, roots):
    """Compute shortest distances using names, independently of ABI packing."""
    distances = {name: 0 for name in roots}
    pending = deque(roots)
    while pending:
        node = pending.popleft()
        for target in graph[node]:
            if target not in distances:
                distances[target] = distances[node] + 1
                pending.append(target)
    return ({name for name, distance in distances.items() if distance == 1},
            {name for name, distance in distances.items() if distance >= 2})


def preview(graph, roots):
    """Return impact lists in graph insertion order for 1..12 named nodes.

    Rows list dependencies. Roots must be nonempty, distinct graph nodes;
    unknown targets and self edges are rejected before calling native code.
    Other cycles are permitted. Inputs are neither mutated nor reread.
    """
    names = list(graph)
    if not 1 <= len(names) <= 12:
        raise ValueError('impact preview requires 1..12 nodes')
    indices = {name: index for index, name in enumerate(names)}
    roots = tuple(roots)
    if (not roots or len(set(roots)) != len(roots)
            or any(name not in indices for name in roots)):
        raise ValueError('impact roots must be distinct graph nodes and nonempty')
    rows = {}
    reversed_rows = {name: [] for name in names}
    words = [0, 0, 0]
    for index, name in enumerate(names):
        targets = tuple(graph[name])
        if any(target not in indices or target == name for target in targets):
            raise ValueError('impact edges must reference other graph nodes')
        rows[name] = targets
        mask = 0
        for target in targets:
            mask |= 1 << indices[target]
            reversed_rows[target].append(name)
        words[index // 4] |= mask << ((index % 4) * 12)
    groups = _closure(rows, roots) + _closure(reversed_rows, roots)
    expected = tuple(sum(1 << indices[name] for name in group) for group in groups)
    root_mask = sum(1 << indices[name] for name in roots)
    try:
        import native_metrics
        native = native_metrics.call('ccc_code_impact', len(names), root_mask, *words)
    except Exception:
        # Optional native import/call failures use the checked Python closure.
        # The returned engine makes fallback observable to callers.
        native = None
    if type(native) is int and 0 <= native < (1 << 48):
        masks = tuple((native >> shift) & 0xfff for shift in (0, 12, 24, 36))
        if masks == expected:
            # Validated masks are the output source: bit i selects names[i].
            result = {'engine': 'rust'}
            result.update((field, [name for index, name in enumerate(names)
                                   if mask & (1 << index)])
                          for field, mask in zip(_FIELDS, masks))
            return result
    result = {'engine': 'python'}
    result.update((field, [name for name in names if name in group])
                  for field, group in zip(_FIELDS, groups))
    return result
