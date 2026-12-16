"""CCC orchestrator decision support."""

MIN_DUPLICATE_CHARS = 256


def measure(files):
    """Measure one historical change for exact duplicate file contents.

    files maps path strings to UTF-8 text strings and is not mutated.
    Returns files (count), bytes (total UTF-8 bytes), duplicates (repeated
    texts beyond the first, counting only exact texts of at least 256
    characters) and saved_bytes (UTF-8 bytes of those duplicate instances).
    saved_bytes is an upper bound, not model usage.
    """
    total_bytes = 0
    duplicates = 0
    saved_bytes = 0
    seen = set()
    for text in files.values():
        size = len(text.encode("utf-8"))
        total_bytes += size
        if len(text) < MIN_DUPLICATE_CHARS:
            continue
        if text in seen:
            duplicates += 1
            saved_bytes += size
        else:
            seen.add(text)
    return {
        "files": len(files),
        "bytes": total_bytes,
        "duplicates": duplicates,
        "saved_bytes": saved_bytes,
    }
