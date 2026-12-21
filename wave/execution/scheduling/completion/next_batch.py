"""Validate fused successful settlement and cache one subsequent dispatch pair."""
from dispatch_batch import _decode_pair


def _plain(encoded):
    """Return a snapshot built only from exact tuples and ints, or None.

    Subclasses may override equality, so only snapshots are compared or kept.
    """
    if type(encoded) is not tuple or len(encoded) != 6:
        return None
    n, rows, lo, hi, done, busy = encoded
    if type(rows) is not tuple and type(rows) is not list:
        return None
    rows = tuple(rows)
    for value in (n, lo, hi, done, busy) + rows:
        if type(value) is not int:
            return None
    return n, rows, lo, hi, done, busy


class NextBatch:
    """Per-run native bridge; every call consumes or invalidates the cached pair.

    ``_prior`` is the (n, rows, lo, hi, done) of the last verified plan. It only
    feeds speculation and may be stale: settlement is checked against the lanes
    the caller finished, and the predicted pair is used only when a freshly
    encoded state equals the predicted one.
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
        if type(name) is str and name == "ccc_dispatch_pair":
            if (cached is not None and all(type(arg) is int for arg in args)
                    and args == cached[0]):
                return cached[1]
        elif (type(name) is str and name == "ccc_settle" and len(args) == 3
              and all(type(arg) is int for arg in args) and args[1:] == (0, 0)):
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
            n, _, lo, hi, done, busy = encoded
            packed = self._native("ccc_dispatch_pair", n, lo, hi, done, busy)
            pair = _decode_pair(packed, encoded, self._consistent)
        if plain is not None and pair is not None:
            self._prior = plain[:5]
        return pair

    def _state(self, prior):
        """Return the state before settlement, encoding only without a prior."""
        running = self._running
        if (type(running) is not dict or type(self._deps) is not dict
                or type(self._results) is not dict):
            return None
        if not 1 <= len(running) <= 2:
            return None
        limit = 8 if prior is None else prior[0]
        busy = 0
        for lane in running.values():
            if type(lane) is not int or not 1 <= lane <= limit:
                return None
            bit = 1 << (lane - 1)
            if busy & bit:
                return None
            busy |= bit
        if prior is not None:
            return prior + (busy,)
        return self._encode(self._deps, self._results, set(running.values()))

    def _settle(self, finished):
        # Consume the prior: its done mask is outdated once this call returns.
        prior, self._prior = self._prior, None
        if not 0 < finished < 256:
            return None
        low = finished & -finished
        high = finished ^ low
        if high & (high - 1):  # More than two finished lanes.
            return None
        state = self._state(prior)
        if state is None:
            return None
        n, rows, lo, hi, done, busy = state
        if busy & done or finished & ~busy:
            return None
        order = low.bit_length() | high.bit_length() << 4
        expected = order | (finished << 8) | (1 << 22)
        try:
            packed = self._native("ccc_settle_next", n, lo, hi, done,
                                  busy | (finished << 8))
        except Exception:
            # The optional fused export cannot replace legacy settlement errors.
            return None
        if type(packed) is not int or not 0 <= packed < (1 << 40):
            return None
        settled, packed_pair = packed & ((1 << 24) - 1), packed >> 24
        if settled != expected:
            return None
        post = (n, rows, lo, hi, done | finished, busy ^ finished)
        pair = _decode_pair(packed_pair, post, self._consistent)
        if pair is None:
            return None
        # A prior is already plain, so only a fresh encoding needs the check.
        predicted = _plain(post) if prior is None else post
        self._cached = (post[:1] + post[2:], packed_pair, predicted, pair)
        return settled
