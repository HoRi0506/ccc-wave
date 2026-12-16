"""CCC orchestrator decision support."""


def compact(body):
    """Replace duplicate long candidate sources with references to the first file."""
    if 'candidate_copy_of' in body:
        return body

    candidate = body.get('candidate')
    if not isinstance(candidate, dict):
        return body
    files = candidate.get('files')
    if not isinstance(files, dict):
        return body
    if any(not isinstance(name, str) or not isinstance(source, str)
           for name, source in files.items()):
        return body

    first_names = {}
    retained_files = {}
    copy_of = {}
    for name, source in files.items():
        if len(source) >= 256:
            if source in first_names:
                copy_of[name] = first_names[source]
                continue
            first_names[source] = name
        retained_files[name] = source

    if not copy_of:
        return body

    updated_candidate = candidate.copy()
    updated_candidate['files'] = retained_files
    updated_body = body.copy()
    updated_body['candidate'] = updated_candidate
    updated_body['candidate_copy_of'] = copy_of
    return updated_body
