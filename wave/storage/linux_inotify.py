"""CCC orchestrator decision support."""

import native_metrics


def removed(data: bytes) -> bool:
    """Detect removal events, rejecting empty or truncated inotify reads."""
    if type(data) is bytes and len(data) <= 65536:
        try:
            functions = native_metrics._load()
            function = None if functions is None else functions.get("ccc_inotify_removed")
            if function is not None:
                result = function(data, len(data))
                if type(result) is int and result in (0, 1):
                    return bool(result)
        except Exception:
            pass
    return _removed_python(data)


def _removed_python(data: bytes) -> bool:
    """Preserve legacy parsing and its error messages for every fallback."""
    size = len(data)
    if size == 0:
        raise ValueError("Empty inotify read")

    removal_flags = 0x0400 | 0x0800 | 0x2000 | 0x4000 | 0x8000
    offset = 0
    found_removal = False
    while offset < size:
        header_end = offset + 16
        if header_end > size:
            raise ValueError("Truncated inotify header")

        mask = int.from_bytes(data[offset + 4:offset + 8], "little")
        name_length = int.from_bytes(data[offset + 12:header_end], "little")
        record_end = header_end + name_length
        if record_end > size:
            raise ValueError("Truncated inotify name")

        if mask & removal_flags:
            found_removal = True
        offset = record_end

    return found_removal
