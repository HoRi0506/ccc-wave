"""Offline worker selection.

Ranking is offline planning only and grants no fallback permission. The host
binds catalog, effort, sessions, budget and validation separately.
"""

try:
    from native_metrics import call as _native_call
except ImportError:
    _native_call = None

_KINDS = ("implement", "repair", "tests")
_SIZES = ("small", "large")
_PROVIDERS = ("codex", "claude")
_REVIEWERS = {"codex": "claude-odyssey", "claude": "codex-verifier"}

_SIZE_CODES = {"small": 0, "large": 1}
_PREFERENCE_CODES = {None: 0, "codex": 1, "claude": 2}
_PROVIDER_RESULTS = {1: "codex", 2: "claude"}


def _native(name, *args):
    """Return an exact int from the optional native export, else None."""
    if _native_call is None:
        return None
    try:
        result = _native_call(name, *args)
    except Exception:
        return None
    return result if type(result) is int else None


def _require(value, allowed, name):
    # Exact str type is checked first so unhashable or other inputs never reach
    # the membership test.
    if type(value) is not str or value not in allowed:
        raise ValueError("invalid %s: %r" % (name, value))


def _entry(kind, provider):
    worker = "test-writer" if kind == "tests" else provider + "-worker"
    return (worker, provider, _REVIEWERS[provider])


def _python_first(size, preferred):
    if preferred is None:
        return "claude" if size == "small" else "codex"
    return preferred


def rank(kind, size, preferred=None):
    """Return a fresh ordered list of two (worker_id, provider, reviewer_id)."""
    _require(kind, _KINDS, "kind")
    _require(size, _SIZES, "size")
    if preferred is not None:
        _require(preferred, _PROVIDERS, "preferred")
    native = _native("ccc_rank", _SIZE_CODES[size], _PREFERENCE_CODES[preferred])
    first = _PROVIDER_RESULTS.get(native)
    if first is None:
        first = _python_first(size, preferred)
    second = "codex" if first == "claude" else "claude"
    return [_entry(kind, first), _entry(kind, second)]
