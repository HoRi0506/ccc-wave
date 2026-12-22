"""Order volatile assignment metadata after reusable provider input.

Only top-level key order changes. Fields, values and arrays stay as given.
"""

MIN_ORIGINALS_BYTES = 4096


def _assigned_plan(body):
    assignment = body.get('assignment')
    plan = body.get('plan')
    if not isinstance(assignment, dict) or not isinstance(plan, dict):
        return False
    context = assignment.get('context')
    return ('sha256' in assignment
            and isinstance(context, dict) and isinstance(context.get('nodes'), list)
            and plan.get('mode') == 'code'
            and isinstance(body.get('roles'), list)
            and isinstance(body.get('verification'), str)
            and 'plan_digest' in body
            and 'task' not in body and 'tasks' not in body)


def _assigned_peer(body, review_provider, size):
    return (review_provider in ('codex', 'claude')
            and 'tasks' not in body
            and all(isinstance(body.get(key), dict)
                    for key in ('task', 'originals', 'candidate', 'assignment'))
            and 'sha256' in body['assignment']
            and size(body['originals']) >= MIN_ORIGINALS_BYTES)


def assignment_last(body, size, *, final_lane=None, review_provider=None):
    """Return body with assignment, then plan_digest, last for the two known shapes."""
    if final_lane is not None:
        return body
    if not (_assigned_plan(body) or _assigned_peer(body, review_provider, size)):
        return body
    moved = ('assignment', 'plan_digest')
    result = {key: value for key, value in body.items() if key not in moved}
    result.update((key, body[key]) for key in moved if key in body)
    return result
