"""Identify conservative pair candidates before assignment. Never change a plan."""
from pathlib import Path

from assignment import compile_plan
from pair_capacity import pair_indices

# Bound the additional context a worker may have to read. This is a byte
# heuristic, not a token estimate or a guarantee of cheaper execution.
PAIR_BYTES = 8192


def _key(node, linked):
    if (node['id'] in linked or node['kind'] != 'implement' or node['size'] != 'small'
            or len(node['files']) != 1 or node['selected'] != 1):
        return None
    file = Path(node['files'][0])
    chosen = node['candidates'][0]
    return (node['done'], file.parent, file.suffix, chosen['worker']['id'],
            chosen['reviewer']['id'], tuple(node.get('skills', ())))


def preview(plan):
    draft, clean, roles, sources = compile_plan(plan)
    table = draft['table']
    nodes = table['nodes']
    linked = {key for node in nodes if node['depends_on']
              for key in [node['id'], *node['depends_on']]}
    groups = {}
    for index, (node, task) in enumerate(zip(nodes, clean['tasks'])):
        key = _key(node, linked)
        if not key or plan.get('workbench') or len(task['question']) > 2000:
            continue
        size = sum(len(value.encode()) for value in
                   (sources[node['files'][0]], task['question'], node['done']))
        if size > PAIR_BYTES:
            continue
        groups.setdefault(key, []).append((index, size))

    # At most eight lanes. A small-small pair can strand two larger partners.
    indices = []
    for group in groups.values():
        for left, right in pair_indices([size for _, size in group], PAIR_BYTES):
            indices.append((group[left][0], group[right][0]))
    pairs = [[nodes[i]['id'], nodes[j]['id']] for i, j in sorted(indices)]

    from flow import budget
    result = dict(state='consider_grouping' if pairs else 'keep_split', pairs=pairs,
                  max_calls=table['max_calls'], hypothetical_max_calls=budget(
                      clean, roles[:len(roles) - len(pairs)]) - 1,
                  model_calls=0, dispatchable=False)
    if any('code-graph' in node.get('skills', []) for node in nodes):
        from graph_advice import advise
        result['graph'] = advise(plan, nodes)
    return result
