"""Identify conservative pair candidates before assignment. Never change a plan."""
from pathlib import Path

from assignment import compile_plan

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
            chosen['reviewer']['id'])


def preview(plan):
    draft, clean, roles, sources = compile_plan(plan)
    table = draft['table']
    nodes = table['nodes']
    linked = {key for node in nodes if node['depends_on']
              for key in [node['id'], *node['depends_on']]}
    waiting = {}
    pairs = []
    for node, task in zip(nodes, clean['tasks']):
        key = _key(node, linked)
        if not key or plan.get('workbench') or len(task['question']) > 2000:
            continue
        size = sum(len(value.encode()) for value in
                   (sources[node['files'][0]], task['question'], node['done']))
        if size > PAIR_BYTES:
            continue
        previous = waiting.get(key)
        if previous is None or previous[1] + size > PAIR_BYTES:
            if previous is None or size < previous[1]:
                waiting[key] = (node['id'], size)
            continue
        pairs.append([previous[0], node['id']])
        del waiting[key]

    from flow import budget
    return dict(state='consider_grouping' if pairs else 'keep_split', pairs=pairs,
                max_calls=table['max_calls'], hypothetical_max_calls=budget(
                    clean, roles[:len(roles) - len(pairs)]) - 1,
                model_calls=0, dispatchable=False)
