"""CCC orchestrator decision support."""


def arrange(sources, files):
    """Order sources with read-only names first and writable names last.

    If files is empty, has duplicates or names an unknown source, return a
    shallow copy of sources in their original order. Otherwise return a new
    dict sorted by name within each group. Inputs are never mutated.
    """
    writable = set(files)
    valid = (
        bool(files)
        and len(writable) == len(files)
        and all(name in sources for name in files)
    )
    if not valid:
        return dict(sources)
    ordered_names = sorted(sources, key=lambda name: (name in writable, name))
    return {name: sources[name] for name in ordered_names}


def worker_input(body, provider):
    """Only serialize worker-relevant fields. Host records retain both plan hashes."""
    sources = body.get('sources')
    task = body.get('task')
    if (not isinstance(sources, dict) or not isinstance(task, dict)
            or 'tasks' in body or 'source_copy_of' in body):
        return body
    files = task.get('files')
    if not isinstance(files, list) or not all(isinstance(x, str) for x in files):
        return body
    updated = dict(body, sources=arrange(sources, files))
    assignment = body.get('assignment')
    if provider in ('codex', 'claude') and isinstance(assignment, dict):
        context = assignment.get('context')
        if isinstance(context, dict) and 'scope_key' in context and 'sha256' in assignment:
            visible = dict(assignment)
            visible.pop('sha256')
            visible['context'] = {k:v for k,v in context.items() if k != 'scope_key'}
            updated['assignment'] = visible
    return updated
