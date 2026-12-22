"""Per-batch lane selection that plans up to two submissions in one native call.

Scheduler helpers are injected so this module never imports ready_queue back.
"""

_PAIR_SLOTS = 2  # The native reply carries exactly two lane fields.


def _plain(encoded):
    """Return a snapshot built only from exact tuples and ints, or None.

    Subclasses may override equality, so only snapshots are compared or kept.
    """
    if type(encoded) is not tuple or len(encoded) != 6:
        return None
    n, rows, *masks = encoded
    if type(rows) is not tuple and type(rows) is not list:
        return None
    plain = (n, tuple(rows), *masks)
    return plain if all(type(v) is int for v in (n, *masks, *plain[1])) else None


def _free_slots(busy):
    if type(busy) is int and busy >= 0 and not busy & (busy - 1):
        return 1 if busy else _PAIR_SLOTS
    # Other values may override arithmetic or truth; bin() only uses __index__.
    return _PAIR_SLOTS - bin(busy).count("1")


def _decode_pair(packed, encoded, consistent):
    """Return verified (first, second), 0 meaning no lane, or None if invalid.

    The reply is ready_mask << 8 | second << 4 | first. The mask covers every
    ready lane, while the picks are its lowest lanes limited to the free slots.
    """
    if type(packed) is not int or packed < 0:
        return None
    n, rows, _, _, done, busy = encoded
    mask, second, first = packed >> 8, (packed >> 4) & 0xF, packed & 0xF
    if not consistent(mask, n, rows, done, busy, first):
        return None
    rest = mask & (mask - 1)
    expected = (rest & -rest).bit_length() if _free_slots(busy) == _PAIR_SLOTS else 0
    return (first, second) if second == expected else None


def _native_pair(native, encoded, consistent):
    """Make one native pair call and return its verified picks, or None."""
    n, _, lo, hi, done, busy = encoded
    packed = native("ccc_dispatch_pair", n, lo, hi, done, busy)
    return _decode_pair(packed, encoded, consistent)


class DispatchBatch:
    """One-reservation lane selector; create a new one for each submission batch.

    At most one native pair call is made. The second pick is reused only while
    the scheduler state is exactly the planned state plus the first pick.
    Every other case is answered by the injected fallback selector.
    """

    __slots__ = ("_encode", "_native", "_consistent", "_fallback", "_planned", "_reserved")

    def __init__(self, encode, native, consistent, fallback):
        self._encode = encode
        self._native = native  # None when no native library is available.
        self._consistent = consistent
        self._fallback = fallback
        self._planned = False
        self._reserved = None  # (plain expected state, second pick) or None

    def next_lane(self, deps, results, running_lanes):
        """Return the next lane to submit, or None when nothing is ready."""
        reserved, self._reserved = self._reserved, None
        lane = None  # None falls back, while 0 is a verified "no lane".
        if not self._planned:
            self._planned = True
            if self._native is not None:
                lane = self._plan(self._encode(deps, results, running_lanes))
        elif (reserved is not None
              and _plain(self._encode(deps, results, running_lanes)) == reserved[0]):
            lane = reserved[1]
        if lane is None:
            return self._fallback(deps, results, running_lanes)
        return lane or None

    def _plan(self, encoded):
        """Return the first pick (0 for no lane), or None to fall back."""
        if encoded is None:
            return None
        _, _, _, _, _, busy = encoded
        free = _free_slots(busy)
        if free < 1:
            return None
        from next_batch import NextBatch  # Lazy: next_batch imports this module.

        if type(self._native) is NextBatch:
            pair = self._native.plan(encoded)
            plain = self._native._prior  # The snapshot plan() just validated, or None.
        else:
            plain = _plain(encoded)  # Taken before native code can run.
            pair = _native_pair(self._native, encoded, self._consistent)
        if pair is None:
            return None
        first, second = pair
        if first and free == _PAIR_SLOTS and plain is not None:
            # Two free slots mean nothing was busy before the first pick.
            self._reserved = (plain[:5] + (1 << (first - 1),), second)
        return first
