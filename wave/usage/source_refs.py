"""CCC orchestrator decision support."""

MIN_SHARED_LENGTH = 256


def split_copies(texts):
    """Split a filename-to-text mapping into (kept, copy_of) without mutation.

    Texts of at least MIN_SHARED_LENGTH characters that repeat keep only their
    first filename; copy_of maps each later filename to that first one. Both
    results follow the input order. Callers validate the mapping and choose
    the alias key, so each namespace stays separate.
    """
    first_name_by_text = {}
    kept = {}
    copy_of = {}
    for name, text in texts.items():
        if len(text) >= MIN_SHARED_LENGTH:
            if text in first_name_by_text:
                copy_of[name] = first_name_by_text[text]
                continue
            first_name_by_text[text] = name
        kept[name] = text
    return kept, copy_of


def compact(body, *, mapping_key="originals", alias_key="original_copy_of"):
    """Drop repeated long texts in body[mapping_key], recording them in alias_key.

    Returns a new shallow plain dict, or body itself when alias_key is already
    present, the mapping is missing or empty, or nothing is removed. Callers
    with untrusted input validate the mapping's names and texts first.
    """
    if alias_key in body:
        return body
    texts = body.get(mapping_key)
    if not texts:
        return body
    kept, copy_of = split_copies(texts)
    if not copy_of:
        return body
    # dict() avoids invoking copy methods overridden by dict subclasses.
    result = dict(body)
    result[mapping_key] = kept
    result[alias_key] = copy_of
    return result
