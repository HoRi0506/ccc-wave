"""CCC orchestrator decision support."""

REVIEW_MIN_BYTES = 4096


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


def review_input(body, size):
    """Put read-only originals before writable ones in a single-task peer review.

    Only key order changes. Unsupported shapes, aliased originals, short
    originals and unchanged ordering return the same body object.
    Inputs are never mutated.
    """
    if (not isinstance(body, dict) or 'candidate' not in body
            or 'tasks' in body or 'original_copy_of' in body):
        return body
    originals = body.get('originals')
    task = body.get('task')
    if not isinstance(originals, dict) or not isinstance(task, dict):
        return body
    files = task.get('files')
    if not isinstance(files, list) or not all(type(x) is str for x in files):
        return body
    # Check every key and value before sizing or sorting.
    if not all(type(k) is str and type(v) is str for k, v in originals.items()):
        return body
    if size(originals) < REVIEW_MIN_BYTES:
        return body
    arranged = arrange(originals, files)
    if list(arranged) == list(originals):
        return body
    return dict(body, originals=arranged)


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
