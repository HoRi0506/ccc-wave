"""Compact provider transport. Receipt digests keep the canonical plan encoding."""
import json


def ordered(values, first, last=()):
    middle = sorted(values.keys() - set(first) - set(last))
    return {k: values[k] for k in (*first, *middle, *last) if k in values}


def prompt_bytes(contract, data):
    # Keep role text and source context stable across changes to correction evidence.
    body = ordered(data, ('assignment', 'verification', 'roles', 'sources', 'originals',
                          'task', 'tasks'),
                   ('candidate', 'files', 'previous', 'findings', 'test_report', 'plan_digest'))
    if isinstance(body.get('assignment'), dict):
        assignment = ordered(body['assignment'], ('instructions', 'role_id'), ('sha256',))
        if isinstance(assignment.get('context'), dict):
            from role_refs import compact_roles
            context = compact_roles(assignment['context'])
            assignment['context'] = ordered(context, ('role_definitions','execution', 'purpose'),
                                            ('scope_key', 'reuse', 'retry'))
        body['assignment'] = assignment
    if isinstance(body.get('task'), dict):
        body['task'] = ordered(body['task'], (), ('reviewed_inputs',))
    envelope = dict(contract=contract, input=body)
    return json.dumps(envelope, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode()
