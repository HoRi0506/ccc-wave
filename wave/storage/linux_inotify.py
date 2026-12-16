"""CCC orchestrator decision support."""


def removed(data: bytes) -> bool:
    """Detect removal events, rejecting empty or truncated inotify reads."""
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
