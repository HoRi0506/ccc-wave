"""CCC orchestrator decision support."""
# split_copies is re-exported to keep this module's existing import surface.
from source_refs import compact as _compact_mapping, split_copies  # noqa: F401


def compact(body):
    """Replace repeated long source texts with filename aliases without mutation."""
    if type(body) is not dict or 'source_copy_of' in body or 'tasks' in body:
        return body

    task = body.get('task')
    sources = body.get('sources')
    if type(task) is not dict or type(sources) is not dict or not sources:
        return body
    if any(type(name) is not str or not name or type(text) is not str
           for name, text in sources.items()):
        return body

    files = task.get('files')
    if type(files) is not list or not files:
        return body
    # Check exact types first so that only plain strings are ever hashed.
    if any(type(name) is not str or not name or name not in sources for name in files):
        return body
    if len(set(files)) != len(files):
        return body

    return _compact_mapping(body, mapping_key='sources', alias_key='source_copy_of')
