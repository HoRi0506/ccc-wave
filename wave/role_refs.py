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
    """Lift a single identical acceptance criterion only in multi-node plan review."""
    nodes = context.get('nodes')
    if not isinstance(nodes, list) or len(nodes) < 2 or 'done_for_all_nodes' in context:
        return context
    if not all(isinstance(n, dict) and isinstance(n.get('done'), str) for n in nodes):
        return context
    common = nodes[0]['done']
    if not common.strip() or any(n['done'] != common for n in nodes):
        return context
    projected = [{k: v for k, v in node.items() if k != 'done'} for node in nodes]
    result = dict(context, nodes=projected, done_for_all_nodes=common)
    return result if _size(result) < _size(context) else context
