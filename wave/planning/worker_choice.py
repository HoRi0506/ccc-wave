"""Worker eligibility."""

_WORKERS = frozenset(("codex", "claude"))
_STATUSES = frozenset(("ready", "unknown", "unavailable"))


def choose(order, availability, allow_fallback):
    """Return the 1-based rank of the worker to pre-approve.

    Statuses describe worker eligibility only. "unknown" keeps the original
    preference and is not proof of readiness. Raises ValueError on malformed
    input or when no worker is eligible.
    """
    if (
        type(order) is not list
        or len(order) != 2
        or not all(type(name) is str for name in order)
        or set(order) != _WORKERS
    ):
        raise ValueError("order must list 'codex' and 'claude' exactly once each")
    if (
        type(availability) is not dict
        or len(availability) != 2
        or not all(type(key) is str for key in availability)
        or set(availability) != _WORKERS
    ):
        raise ValueError("availability must have exactly 'codex' and 'claude' keys")
    if not all(
        type(status) is str and status in _STATUSES
        for status in availability.values()
    ):
        raise ValueError("availability values must be 'ready', 'unknown' or 'unavailable'")
    if type(allow_fallback) is not bool:
        raise ValueError("allow_fallback must be a bool")

    first, second = availability[order[0]], availability[order[1]]
    if first in ("ready", "unknown"):
        return 1
    if allow_fallback and second == "ready":
        return 2
    raise ValueError("no eligible worker")
