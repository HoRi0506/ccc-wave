"""Admission of additional work."""


def _exact_int(value):
    return type(value) is int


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
    if stopped:
        return "stop"
    if rank == 0 and active < capacity:
        return "start"
    return "wait"
