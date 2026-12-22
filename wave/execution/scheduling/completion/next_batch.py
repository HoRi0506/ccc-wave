"""Validate fused successful settlement and cache one subsequent dispatch pair."""
from dispatch_batch import _decode_pair, _native_pair, _plain
from lane_encoding import _MAX_NATIVE_LANES, _lane_mask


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
