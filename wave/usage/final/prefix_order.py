"""Field order for large final review packets. Values never change."""

MIN_BYTES = 4096


def originals_first(body, size):
    """Put large plain originals before task-specific fields.

    Return body itself when originals are aliased, malformed or small. All other
    fields keep their relative order. size returns the encoded size in bytes;
    validated text lengths can prove the threshold without serialization.
    """
    if 'original_copy_of' in body:
        return body
    originals = body.get('originals')
    if type(originals) is not dict or not originals:
        return body
    if any(type(name) is not str or type(text) is not str
           for name, text in originals.items()):
        return body
    if (sum(map(len, originals.values())) < MIN_BYTES
            and size(originals) < MIN_BYTES):
        return body
    return {'originals': originals,
            **{key: value for key, value in body.items() if key != 'originals'}}
