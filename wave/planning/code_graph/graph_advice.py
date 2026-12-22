"""Advise on file-level task separation. Never change a plan or dispatch work."""
from pathlib import Path

MAX_TARGETS = 8
MAX_NAMES = 12
FIELDS = {'groups', 'parallel_limit', 'conflicts', 'engine', 'state', 'model_calls',
          'dispatchable', 'source_sha256', 'required', 'uncertain', 'method'}


def _require(condition):
    if not condition:
        raise ValueError('graph advice unavailable')


def _names(nodes):
    """Return unique write targets, then targets plus deduped tests and context."""
    _require(1 <= len(nodes) <= MAX_TARGETS)
    targets, extra = [], []
    for node in nodes:
        files = node['files']
        related = (node.get('tests', []), node.get('context', []))
        _require(all(isinstance(paths, (list, tuple)) for paths in (files, *related)))
        _require(len(files) >= 1)
        targets.extend(files)
        extra.extend(name for paths in related for name in paths)
    # The native split accepts at most this many write files across all tasks.
    _require(len(targets) <= MAX_TARGETS)
    _require(all(isinstance(name, str) and name for name in targets + extra))
    _require(len(set(targets)) == len(targets))
    names = list(dict.fromkeys(targets + extra))
    _require(len(names) <= MAX_NAMES)
    return targets, names


def _snapshot(root, names):
    """Hash only the listed files, and only while the session scope allows it."""
    from session_scope import active, allowed
    from symbol_preview import snapshot
    # allowed() returns None on success and raises ValueError on denial.
    _require(allowed(root, active()) is not False)
    hashes = snapshot(root, list(names))
    _require(isinstance(hashes, dict) and set(hashes) == set(names))
    return hashes


def _name_lists(value):
    """Accept only a list of lists of strings; a bare string is not a list."""
    return type(value) is list and all(
        type(item) is list and all(type(name) is str for name in item)
        for item in value)


def _check(result, targets, hashes, uncertain):
    """Reject any split that is not advisory or does not cover each target once."""
    _require(isinstance(result, dict) and set(result) == FIELDS)
    groups, conflicts = result['groups'], result['conflicts']
    _require(_name_lists(groups) and _name_lists(conflicts))
    _require(all(groups))
    _require(sorted(name for group in groups for name in group) == sorted(targets))
    _require(all(len(pair) == 2 and pair[0] != pair[1] and set(pair) <= set(targets)
                 for pair in conflicts))
    # bool and float compare equal to int, so check the exact type first.
    _require(type(result['parallel_limit']) is int and type(result['model_calls']) is int)
    _require(result['parallel_limit'] == min(2, len(groups)))
    _require(result['model_calls'] == 0 and result['dispatchable'] is False)
    _require(result['engine'] in ('rust', 'python') and result['state'] == 'advisory')
    _require(result['method'] == 'lexical')
    _require(result['source_sha256'] == hashes and result['required'] == targets
             and result['uncertain'] == uncertain)


def _task_groups(nodes, groups):
    """Project checked file groups onto tasks, so that each task appears once."""
    owners = {name: index for index, node in enumerate(nodes) for name in node['files']}
    projected = [[owners[name] for name in group] for group in groups]
    # With one file per task the projection is one-to-one and keeps the split order.
    if any(len(node['files']) > 1 for node in nodes):
        merged = []
        for members in map(set, projected):
            # A task owning files in several groups joins all of those groups.
            shared = [other for other in merged if other & members]
            merged = [other for other in merged if not other & members]
            merged.append(members.union(*shared))
        projected = sorted(sorted(members) for members in merged)
    return [[nodes[index]['id'] for index in group] for group in projected]


def _advise(plan, nodes):
    targets, names = _names(nodes)
    root = Path(plan['root']).resolve(strict=True)
    hashes = _snapshot(root, names)

    from graph_cache import edges
    from parallel_preview import split
    from repo_map import analyze
    graph, uncertain, hits = edges(root, list(names), dict(hashes), analyze)
    _require(type(hits) is int and hits >= 0)
    result = split(dict(edges=graph, required=list(targets), uncertain=uncertain,
                        source_sha256=dict(hashes)))
    _check(result, targets, hashes, uncertain)
    _require(_snapshot(root, names) == hashes)

    task_groups = _task_groups(nodes, result['groups'])
    # Declared dependencies always take precedence over these groups.
    return dict(result, cache_hits=hits, task_groups=task_groups,
                parallel_limit=min(2, len(task_groups)),
                linked=any(bool(node['depends_on']) for node in nodes))


def advise(plan, nodes):
    try:
        return _advise(plan, nodes)
    except Exception:
        # Optional advice must not break the legacy preview. The failure stays
        # visible as an explicit state; details are withheld by contract.
        return dict(state='unavailable', dispatchable=False, model_calls=0)
