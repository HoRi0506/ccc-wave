"""Verified native dispatch pairs and reuse across successful settlements.

Scheduler helpers are injected so this module never imports ready_queue back.
"""
from lane_encoding import _MAX_NATIVE_LANES, _lane_mask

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


def _verify_ready(packed, picks, encoded, consistent):
    """Return (ready mask, busy) for a verified scalar or pair reply, or None.

    The reply is ready_mask << 4 * picks | pick nibbles, lowest pick first. The
    mask covers every ready lane and the lowest nibble must be its lowest lane.
    ``encoded`` is unpacked once, so busy is the value the mask was checked with.
    """
    if type(packed) is not int or packed < 0:
        return None
    n, rows, _, _, done, busy = encoded
    mask = packed >> (4 * picks)
    if not consistent(mask, n, rows, done, busy, packed & 0xF):
        return None
    return mask, busy


def _decode_pair(packed, encoded, consistent):
    """Return verified (first, second), 0 meaning no lane, or None if invalid.

    The second pick is the next ready lane, or 0 unless both slots are free.
    """
    verified = _verify_ready(packed, _PAIR_SLOTS, encoded, consistent)
    if verified is None:
        return None
    mask, busy = verified
    rest = mask & (mask - 1)
    expected = (rest & -rest).bit_length() if _free_slots(busy) == _PAIR_SLOTS else 0
    second = (packed >> 4) & 0xF
    return (packed & 0xF, second) if second == expected else None


def _native_pair(native, encoded, consistent):
    """Make one native pair call and return its verified picks, or None."""
    n, _, lo, hi, done, busy = encoded
    packed = native("ccc_dispatch_pair", n, lo, hi, done, busy)
    return _decode_pair(packed, encoded, consistent)


class NextBatch:
    """Per-run native bridge; every call consumes or invalidates the cached pair.

    ``_prior`` is the plain (n, rows, lo, hi, done) of the last verified plan.
    DispatchBatch reads it right after plan() to reserve the second pick. For
    settlement it is speculative and may be stale: the reply is checked against
    the lanes the caller finished, and the predicted pair is used only when a
    freshly encoded state equals the predicted one.
    """

    __slots__ = ("_native", "_encode", "_consistent", "_deps", "_results",
                 "_running", "_cached", "_prior")

    def __init__(self, native, encode, consistent, deps, results, running):
        self._native = native
        self._encode = encode
        self._consistent = consistent
        self._deps = deps
        self._results = results
        self._running = running
        # (native arguments, packed pair, plain predicted state or None, pair)
        self._cached = None
        self._prior = None

    def __call__(self, name, *args):
        cached, self._cached = self._cached, None
        if self._native is None:
            return None
        if type(name) is str and all(type(arg) is int for arg in args):
            if name == "ccc_dispatch_pair":
                if cached is not None and args == cached[0]:
                    return cached[1]
            elif name == "ccc_settle" and len(args) == 3 and args[1:] == (0, 0):
                settled = self._settle(args[0])
                if settled is not None:
                    return settled
        return self._native(name, *args)

    def plan(self, encoded):
        """Return the verified (first, second) for a fresh encoding, or None."""
        cached, self._cached = self._cached, None
        self._prior = None
        if self._native is None:
            return None
        plain = _plain(encoded)
        if plain is not None and cached is not None and plain == cached[2]:
            pair = cached[3]  # Decoded and verified against this state in _settle.
        else:
            pair = _native_pair(self._native, encoded, self._consistent)
        if plain is not None and pair is not None:
            self._prior = plain[:5]
        return pair

    def _state(self, prior):
        """Return the state before settlement, encoding only without a prior."""
        if any(type(state) is not dict
               for state in (self._running, self._deps, self._results)):
            return None
        lanes = list(self._running.values())
        if not 1 <= len(lanes) <= 2:
            return None
        busy = _lane_mask(lanes, _MAX_NATIVE_LANES if prior is None else prior[0])
        # One bit per running future proves the lanes distinct.
        if busy is None or bin(busy).count("1") != len(lanes):
            return None
        if prior is None:
            return self._encode(self._deps, self._results, set(lanes))
        return prior + (busy,)

    def _settle(self, finished):
        # Consume the prior: its done mask is outdated once this call returns.
        prior, self._prior = self._prior, None
        low = finished & -finished
        high = finished ^ low
        if not 0 < finished < 256 or high & (high - 1):  # One or two lanes only.
            return None
        state = self._state(prior)
        if state is None:
            return None
        n, rows, lo, hi, done, busy = state
        if busy & done or finished & ~busy:
            return None
        try:
            packed = self._native("ccc_settle_next", n, lo, hi, done,
                                  busy | (finished << 8))
        except Exception:
            # The optional fused export cannot replace legacy settlement errors.
            return None
        settled = low.bit_length() | high.bit_length() << 4 | finished << 8 | 1 << 22
        if (type(packed) is not int or not 0 <= packed < 1 << 40
                or packed & 0xFFFFFF != settled):
            return None
        post = (n, rows, lo, hi, done | finished, busy ^ finished)
        pair = _decode_pair(packed >> 24, post, self._consistent)
        if pair is None:
            return None
        # A prior is already plain, so only a fresh encoding needs the check.
        predicted = _plain(post) if prior is None else post
        self._cached = (post[:1] + post[2:], packed >> 24, predicted, pair)
        return settled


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
