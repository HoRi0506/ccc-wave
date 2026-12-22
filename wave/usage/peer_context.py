"""Transport-only aliases, with separate namespaces for originals and edits."""
from source_refs import compact as originals, split_copies


def candidates(body):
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

    retained_files, copy_of = split_copies(files)
    if not copy_of:
        return body

    updated_candidate = candidate.copy()
    updated_candidate['files'] = retained_files
    updated_body = body.copy()
    updated_body['candidate'] = updated_candidate
    updated_body['candidate_copy_of'] = copy_of
    return updated_body


def reduce_review(body, contract, size):
    reduced = originals(body)
    note = (' original_copy_of maps omitted paths to identical content in originals.'
            ' Review each path separately.')
    if reduced is not body and size(reduced) + len(note) < size(body):
        body = reduced
        contract += note
    return body, contract


def reduce_candidate(envelope, size):
    """Leave all bytes before the edits stable, including the review contract."""
    body = envelope['input']
    reduced = candidates(body)
    if reduced is body:
        return envelope
    trial = dict(envelope, input=reduced,
                 review_note='candidate_copy_of maps omitted edits to identical candidate.files '
                             'content. Review each path separately.')
    return trial if size(trial) < size(envelope) else envelope
