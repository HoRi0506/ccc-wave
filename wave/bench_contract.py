"""Isolated CCC worker contract."""

MAX_FILE_BYTES = 81920


def _only_key(reply, key):
    if not isinstance(reply, dict) or list(reply) != [key]:
        raise ValueError("reply must be a dict with only key %r" % key)
    return reply[key]


def select(reply, catalog):
    """Validate a read request and return the requested paths in order."""
    read = _only_key(reply, "read")
    if not isinstance(read, list) or not read:
        raise ValueError("'read' must be a nonempty list")
    result = []
    for item in read:
        if not isinstance(item, str):
            raise ValueError("read entries must be strings")
        if item not in catalog:
            raise ValueError("unknown path: %r" % item)
        if item in result:
            raise ValueError("duplicate path: %r" % item)
        result.append(item)
    return result


def _valid_content(value):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        return False
    try:
        return len(value.encode("utf-8", "strict")) <= MAX_FILE_BYTES
    except UnicodeError:
        return False


def patch(reply, selected, writable):
    """Validate a files reply and return a fresh dict of path -> content."""
    files = _only_key(reply, "files")
    if not isinstance(files, dict) or not files:
        raise ValueError("'files' must be a nonempty dict")
    result = {}
    for path, content in files.items():
        if not isinstance(path, str) or path not in selected or path not in writable:
            raise ValueError("path not selected or not writable: %r" % (path,))
        if not _valid_content(content):
            raise ValueError("invalid content for %r" % path)
        result[path] = content
    return result
