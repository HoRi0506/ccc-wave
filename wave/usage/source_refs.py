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


def compact(body):
    """Drop repeated long originals, recording each copy under original_copy_of.

    Returns a new shallow dict, or body itself when nothing is removed or
    original_copy_of is already present.
    """
    if "original_copy_of" in body:
        return body
    originals = body.get("originals")
    if not originals:
        return body
    kept, copy_of = split_copies(originals)
    if not copy_of:
        return body
    result = dict(body)
    result["originals"] = kept
    result["original_copy_of"] = copy_of
    return result
