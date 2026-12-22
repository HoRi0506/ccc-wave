"""Pure advisory grouping of write targets by reverse impact overlap."""
from impact_preview import preview


def _native_split(edges, targets, expected):
    """Accept native grouping only when it matches independent legacy evidence."""
    n, k = len(edges), len(targets)
    if not (1 <= n <= 12 and 1 <= k <= min(8, n)):
        return None
    if len(set(targets)) != k or any(target not in edges for target in targets):
        return None

    names = targets + [name for name in edges if name not in targets]
    indices = {name: index for index, name in enumerate(names)}
    words = [0, 0, 0]
    try:
        for index, name in enumerate(names):
            for dependency in edges[name]:
                dependency_index = indices[dependency]
                if dependency_index == index:
                    return None
                words[index // 4] |= 1 << (dependency_index + (index % 4) * 12)
        import native_metrics
        packed = native_metrics.call('ccc_code_split', n, k, *words)
    except Exception:
        # The optional ABI must leave the legacy result intact on failure.
        return None
    if type(packed) is not int or packed != expected:
        return None

    conflicts = []
    bit = 0
    for left in range(k):
        for right in range(left + 1, k):
            if packed & (1 << bit):
                conflicts.append([targets[left], targets[right]])
            bit += 1
    components = {}
    for index, target in enumerate(targets):
        label = (packed >> (28 + 3 * index)) & 7
        components.setdefault(label, []).append(target)
    return conflicts, list(components.values())


def split(result):
    """Group validated targets without changing the lexical result or scope."""
    targets = list(result['required'])
    uncertain = list(result['uncertain'])
    footprints = []
    engines = []
    for target in targets:
        impact = preview(result['edges'], [target])
        footprints.append({target}.union(
            impact['direct_dependents'], impact['indirect_dependents']))
        engines.append(impact['engine'])

    parents = list(range(len(targets)))

    def find(index):
        while parents[index] != index:
            index = parents[index]
        return index

    conflicts = []
    expected = 0
    bit = 0
    for left in range(len(targets)):
        for right in range(left + 1, len(targets)):
            if footprints[left].intersection(footprints[right]):
                conflicts.append([targets[left], targets[right]])
                parents[find(right)] = find(left)
                expected |= 1 << bit
            bit += 1

    components = {}
    minimum_indices = {}
    for index, target in enumerate(targets):
        root = find(index)
        components.setdefault(root, []).append(target)
        minimum_indices.setdefault(root, index)
    groups = list(components.values())
    for index in range(len(targets)):
        expected |= minimum_indices[find(index)] << (28 + 3 * index)

    engine = 'rust' if all(item == 'rust' for item in engines) else 'python'
    native = _native_split(result['edges'], targets, expected)
    if native is not None:
        conflicts, groups = native
        engine = 'rust'
    if uncertain:
        groups = [targets[:]] if targets else []

    return dict(
        state='advisory', dispatchable=False, model_calls=0, method='lexical',
        source_sha256=dict(result['source_sha256']), required=targets,
        uncertain=uncertain, groups=groups,
        parallel_limit=min(2, len(groups)), conflicts=conflicts,
        engine=engine)
