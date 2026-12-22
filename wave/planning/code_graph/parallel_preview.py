"""Pure advisory grouping of write targets by reverse impact overlap."""
from impact_preview import preview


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
    for left in range(len(targets)):
        for right in range(left + 1, len(targets)):
            if footprints[left].intersection(footprints[right]):
                conflicts.append([targets[left], targets[right]])
                parents[find(right)] = find(left)

    if uncertain:
        groups = [targets[:]] if targets else []
    else:
        components = {}
        for index, target in enumerate(targets):
            components.setdefault(find(index), []).append(target)
        groups = list(components.values())

    return dict(
        state='advisory', dispatchable=False, model_calls=0, method='lexical',
        source_sha256=dict(result['source_sha256']), required=targets,
        uncertain=uncertain, groups=groups,
        parallel_limit=min(2, len(groups)), conflicts=conflicts,
        engine='rust' if all(engine == 'rust' for engine in engines) else 'python')
