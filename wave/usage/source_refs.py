"""CCC orchestrator decision support."""

MIN_SHARED_LENGTH = 256


def compact(body):
    """Drop repeated long originals, recording each copy under original_copy_of.

    Strings of at least MIN_SHARED_LENGTH characters that repeat keep only
    their first filename. Returns a new shallow dict, or body itself when
    nothing is removed or original_copy_of is already present.
    """
    if "original_copy_of" in body:
        return body
    originals = body.get("originals")
    if not originals:
        return body
    first_name_by_text = {}
    kept = {}
    copy_of = {}
    for name, text in originals.items():
        if len(text) >= MIN_SHARED_LENGTH:
            if text in first_name_by_text:
                copy_of[name] = first_name_by_text[text]
                continue
            first_name_by_text[text] = name
        kept[name] = text
    if not copy_of:
        return body
    result = dict(body)
    result["originals"] = kept
    result["original_copy_of"] = copy_of
    return result
