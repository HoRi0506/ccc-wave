"""Offline worker selection.

Ranking is offline planning only and grants no fallback permission. The host
binds catalog, effort, sessions, budget and validation separately.
"""

_KINDS = ("implement", "repair", "tests")
_SIZES = ("small", "large")
_PROVIDERS = ("codex", "claude")
_REVIEWERS = {"codex": "claude-odyssey", "claude": "codex-verifier"}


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
    _require(size, _SIZES, "size")
    if preferred is None:
        first = "claude" if size == "small" else "codex"
    else:
        _require(preferred, _PROVIDERS, "preferred")
        first = preferred
    second = "codex" if first == "claude" else "claude"
    return [_entry(kind, first), _entry(kind, second)]
