"""Transport-only aliases, with separate namespaces for originals and edits."""
from candidate_refs import compact as candidates
from source_refs import compact as originals


def reduce_review(body, contract, size):
    for reduce_files, key, location in (
            (originals, 'original_copy_of', 'originals'),
            (candidates, 'candidate_copy_of', 'candidate.files')):
        reduced = reduce_files(body)
        note = f' {key} maps omitted paths to identical content in {location}. Review each path separately.'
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
