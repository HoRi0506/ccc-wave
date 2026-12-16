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
