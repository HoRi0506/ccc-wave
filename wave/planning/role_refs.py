"""Lossless role references for the plan review transport only."""
import json


def compact_roles(context):
    nodes = context.get('nodes')
    if not isinstance(nodes, list) or len(nodes) < 2 or 'role_definitions' in context:
        return context
    definitions = {}
    keys = {}
    projected = []
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get('candidates'), list):
            return context
        candidates = []
        for pair in node['candidates']:
            if not isinstance(pair, dict) or pair.keys() != {'worker', 'reviewer'}:
                return context
            links = {}
            for field in ('worker', 'reviewer'):
                role = pair[field]
                if not isinstance(role, dict) or not role.get('id'):
                    return context
                # IDs alone cannot distinguish effort, provider or guidance revisions.
                signature = json.dumps(role, sort_keys=True, allow_nan=False)
                if signature not in keys:
                    ref = 'R' + str(len(keys) + 1)
                    keys[signature] = ref
                    definitions[ref] = role
                links[field] = keys[signature]
            candidates.append(links)
        projected.append(dict(node, candidates=candidates))
    if not definitions:
        return context
    result = dict(context, role_definitions=definitions, nodes=projected)
    return result if _size(result) < _size(context) else context


def _size(value):
    return len(json.dumps(value, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode())


def shared_completion(context):
    """Lift shared acceptance criteria only in multi-node plan review."""
    nodes = context.get('nodes')
    if not isinstance(nodes, list) or len(nodes) < 2 or 'done_for_all_nodes' in context:
        return context
    if not all(isinstance(n, dict) and isinstance(n.get('done'), str) for n in nodes):
        return context
    common = nodes[0]['done']
    if any(n['done'] != common for n in nodes):
        if 'done_definitions' in context or any('done_ref' in n for n in nodes):
            return context
        if any(not n['done'].strip() for n in nodes):
            return context
        counts = {}
        for node in nodes:
            done = node['done']
            counts[done] = counts.get(done, 0) + 1
        definitions = {}
        refs = {}
        for done, count in counts.items():
            if count > 1:
                ref = 'D' + str(len(definitions) + 1)
                definitions[ref] = done
                refs[done] = ref
        if not definitions:
            return context
        projected = []
        for node in nodes:
            ref = refs.get(node['done'])
            if ref is None:
                projected.append(dict(node))
            else:
                projected.append(dict(
                    {k: v for k, v in node.items() if k != 'done'},
                    done_ref=ref,
                ))
        result = dict(context, nodes=projected, done_definitions=definitions)
        return result if _size(result) < _size(context) else context
    if not common.strip() or any(n['done'] != common for n in nodes):
        return context
    projected = [{k: v for k, v in node.items() if k != 'done'} for node in nodes]
    result = dict(context, nodes=projected, done_for_all_nodes=common)
    return result if _size(result) < _size(context) else context
