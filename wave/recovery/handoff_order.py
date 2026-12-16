_HEX = frozenset("0123456789abcdef")
_KEY_LENGTH = 64
_MAX_KEYS = 8


def _valid_key(value):
    if type(value) is not str or len(value) != _KEY_LENGTH:
        return False
    for char in value:
        if char not in _HEX:
            return False
    return True


def _valid_sequence(values):
    if type(values) is not list:
        return False
    count = len(values)
    if count < 1 or count > _MAX_KEYS:
        return False
    seen = set()
    for value in values:
        if not _valid_key(value):
            return False
        if value in seen:
            return False
        seen.add(value)
    return True


def matches(pending, recovered):
    try:
        if not _valid_sequence(pending):
            return False
        if not _valid_sequence(recovered):
            return False
        if len(pending) != len(recovered):
            return False
        for left, right in zip(pending, recovered):
            if left != right:
                return False
        return True
    except Exception:
        return False
