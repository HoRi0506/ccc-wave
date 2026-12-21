"""Admission of additional work."""

try:
    from native_metrics import call as _native_call
except Exception:
    _native_call = None

_ADMIT_CODES = {0: "stop", 1: "wait", 2: "start"}


def _exact_int(value):
    return type(value) is int


def _python_decision(rank, active, capacity, stopped):
    if stopped:
        return "stop"
    if rank == 0 and active < capacity:
        return "start"
    return "wait"


def _native_decision(rank, active, capacity, stopped):
    """Return the decoded native answer, or None when unusable."""
    if _native_call is None:
        return None
    try:
        code = _native_call("ccc_admit", rank, active, capacity, int(stopped))
    except Exception:
        return None
    if type(code) is not int:
        return None
    return _ADMIT_CODES.get(code)


def decision(rank, active, capacity, stopped):
    if type(stopped) is not bool:
        return "stop"
    if not (_exact_int(rank) and _exact_int(active) and _exact_int(capacity)):
        return "stop"
    if not 0 <= rank <= 7:
        return "stop"
    if capacity not in (1, 2):
        return "stop"
    if not 0 <= active <= 2:
        return "stop"
    expected = _python_decision(rank, active, capacity, stopped)
    native = _native_decision(rank, active, capacity, stopped)
    if native is not None and native == expected:
        return native
    return expected


def _native_slot(rank, active, single, collected, stopped):
    """Return the decoded native slot answer, or None when unusable."""
    if _native_call is None:
        return None
    try:
        code = _native_call("ccc_queue_slot", rank, active,
                            int(single), int(collected), int(stopped))
    except Exception:
        return None
    if type(code) is not int:
        return None
    return _ADMIT_CODES.get(code)


def slot_decision(rank, active, single, collected, stopped):
    """Derive capacity and decide; active includes the parent's reserved slot.

    Native answers count only when they match the independent Python decision.
    Non-standard input follows the existing decision() rules.
    """
    capacity = 2 if single or collected else 1
    if not (_exact_int(rank) and 0 <= rank <= 7
            and _exact_int(active) and 0 <= active <= 2
            and all(type(flag) is bool for flag in (single, collected, stopped))):
        return decision(rank, active, capacity, stopped)
    expected = _python_decision(rank, active, capacity, stopped)
    native = _native_slot(rank, active, single, collected, stopped)
    if native is not None and native == expected:
        return native
    return expected
