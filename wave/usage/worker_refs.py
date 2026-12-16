"""CCC orchestrator decision support."""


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
    seen_files = set()
    for name in files:
        if type(name) is not str or not name or name not in sources:
            return body
        if name in seen_files:
            return body
        seen_files.add(name)

    retained_sources = {}
    first_filename = {}
    aliases = {}
    for name, text in sources.items():
        if len(text) >= 256:
            if text in first_filename:
                aliases[name] = first_filename[text]
                continue
            first_filename[text] = name
        retained_sources[name] = text

    if not aliases:
        return body
    result = body.copy()
    result['sources'] = retained_sources
    result['source_copy_of'] = aliases
    return result
