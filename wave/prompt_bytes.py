"""Compact provider transport. Receipt digests keep the canonical plan encoding."""
import json


def ordered(values, first, last=()):
    middle = sorted(values.keys() - set(first) - set(last))
    return {k: values[k] for k in (*first, *middle, *last) if k in values}


def canonical_fields(value):
    """Match the order of nested JSON objects before and after plan persistence."""
    if isinstance(value, dict):
        return {k: canonical_fields(value[k]) for k in sorted(value)}
    if isinstance(value, (tuple, list)):
        return [canonical_fields(v) for v in value]
    return value


def prompt_bytes(contract, data):
    data = canonical_fields(data)
    # Keep role text and source context stable across changes to correction evidence.
    body = ordered(data, ('assignment', 'verification', 'roles', 'sources', 'originals',
                          'task', 'tasks'),
                   ('candidate', 'files', 'previous', 'findings', 'test_report', 'plan_digest'))
    if isinstance(body.get('assignment'), dict):
        assignment = ordered(body['assignment'], ('instructions', 'role_id'), ('sha256',))
        if isinstance(assignment.get('context'), dict):
            from role_refs import compact_roles, shared_completion
            context = compact_roles(assignment['context'])
            if 'plan_digest' in data and 'plan' in data:
                context = shared_completion(context)
            assignment['context'] = ordered(context, ('role_definitions', 'execution', 'purpose',
                                                      'done_for_all_nodes', 'done_definitions'),
                                            ('scope_key', 'reuse', 'retry'))
        body['assignment'] = assignment
    if isinstance(body.get('task'), dict):
        body['task'] = ordered(body['task'], (), ('reviewed_inputs',))
    # All final reviewers see the same merged tree. Keep lane-specific
    # metadata after that tree; each still receives their own assignment.
    if {'originals', 'tasks', 'files', 'checks'} <= body.keys():
        body = ordered(body, ('tasks', 'originals', 'files', 'checks'), ('assignment',))
    envelope = dict(contract=contract, input=body)
    return json.dumps(envelope, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode()
