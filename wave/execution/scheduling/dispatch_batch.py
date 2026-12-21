"""Per-batch lane selection that plans up to two submissions in one native call.

Scheduler helpers are injected so this module never imports ready_queue back.
"""

_PAIR_SLOTS = 2  # The native reply carries exactly two lane fields.


def _free_slots(busy):
    return _PAIR_SLOTS - bin(busy).count("1")  # int.bit_count needs Python 3.10.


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


class DispatchBatch:
    """Lane selector for one submission batch; create a new one for each batch.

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
        self._reserved = None

    def next_lane(self, deps, results, running_lanes):
        """Return the next lane to submit, or None when nothing is ready."""
        choose = self._reuse if self._planned else self._plan
        self._planned = True
        lane = choose(deps, results, running_lanes)
        if lane is None:
            return self._fallback(deps, results, running_lanes)
        return lane or None

    def _plan(self, deps, results, running_lanes):
        """Return the first pick (0 for no lane), or None to fall back."""
        if self._native is None:
            return None
        encoded = self._encode(deps, results, running_lanes)
        if encoded is None:
            return None
        n, rows, lo, hi, done, busy = encoded
        free = _free_slots(busy)
        if free < 1:
            return None
        pair = self._pair(encoded)
        if pair is None:
            return None
        first, second = pair
        if first and free == _PAIR_SLOTS:
            after_first = (n, rows, lo, hi, done, busy | 1 << (first - 1))
            self._reserved = (after_first, second)
        return first

    def _pair(self, encoded):
        """Return the verified pair for a fresh encoding, or None if invalid."""
        from next_batch import NextBatch  # Lazy: next_batch imports this module.

        if type(self._native) is NextBatch:
            return self._native.plan(encoded)
        n, _, lo, hi, done, busy = encoded
        packed = self._native("ccc_dispatch_pair", n, lo, hi, done, busy)
        return _decode_pair(packed, encoded, self._consistent)

    def _reuse(self, deps, results, running_lanes):
        """Return the reserved pick once if the state still matches, else None."""
        reserved, self._reserved = self._reserved, None
        if reserved is None:
            return None
        expected, second = reserved
        return second if self._encode(deps, results, running_lanes) == expected else None
