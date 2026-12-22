"""Offline worker selection.

Ranking is offline planning only and grants no fallback permission. The host
binds catalog, effort, sessions, budget and validation separately.
"""

from native_decision import exact_int

try:
    from native_metrics import call as _native_call
except ImportError:
    _native_call = None

_KINDS = ("implement", "repair", "tests")
_REVIEWERS = {"codex": "claude-odyssey", "claude": "codex-verifier"}

_SIZE_CODES = {"small": 0, "large": 1}
_PREFERENCE_CODES = {None: 0, "codex": 1, "claude": 2}
_PROVIDER_RESULTS = {1: "codex", 2: "claude"}


def _require(value, allowed, name):
    # Exact str type is checked first so unhashable or other inputs never reach
    # the membership test.
    if type(value) is not str or value not in allowed:
        raise ValueError("invalid %s: %r" % (name, value))


def _entry(kind, provider):
    worker = "test-writer" if kind == "tests" else provider + "-worker"
    return (worker, provider, _REVIEWERS[provider])


def rank(kind, size, preferred=None):
    """Return a fresh ordered list of two (worker_id, provider, reviewer_id)."""
    _require(kind, _KINDS, "kind")
    _require(size, _SIZE_CODES, "size")
    if preferred is not None:
        _require(preferred, _REVIEWERS, "preferred")
    native = exact_int(
        _native_call, "ccc_rank", _SIZE_CODES[size], _PREFERENCE_CODES[preferred]
    )
    first = _PROVIDER_RESULTS.get(native, preferred)
    if first is None:
        first = "claude" if size == "small" else "codex"
    second = "codex" if first == "claude" else "claude"
    return [_entry(kind, first), _entry(kind, second)]
