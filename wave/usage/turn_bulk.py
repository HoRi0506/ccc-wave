"""Check contiguous MANY selections at the optional native call site only."""

_MANY = 1 << 56


def select_positions(events, packed, result, fallback):
    """Slice one validated run, otherwise delegate unchanged exactly once.

    Validate every byte independently of the native result: ones throughout
    the run and zeros everywhere outside it. A zero inside the candidate run
    means dispersed selections, so a bounded find falls back before counting.
    Bounded byte searches and counts avoid allocating a position buffer or
    copying any part of the tags.
    """
    if (type(result) is int and result == _MANY
            and type(events) is list and type(packed) is bytes):
        size = len(packed)
        if 1024 <= size <= 8192 and len(events) == size:
            start = packed.find(b'\x01')
            end = packed.rfind(b'\x01') + 1
            if (start >= 0 and end - start >= 5
                    and packed.find(b'\x00', start, end) < 0
                    and packed.count(b'\x01', start, end) == end - start
                    and packed.count(b'\x00', 0, start) == start
                    and packed.count(b'\x00', end) == size - end
                    and len(events) == size):
                return events[start:end]
    return fallback(events, packed, result)
