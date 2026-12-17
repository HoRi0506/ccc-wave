"""Wait for process-group leaders to exit without polling."""

from contextlib import closing
import select
import sys

import native_metrics

_KQUEUE_FACTORY = getattr(select, "kqueue", None)


def _native_queue(queue, pids):
    """Borrow only a real queue created by the unchanged builtin factory."""
    if (
        sys.platform != "darwin"
        or not 1 <= len(pids) <= 8
        or any(type(pid) is not int or not 2 <= pid <= 2 ** 31 - 1 for pid in pids)
        or type(_KQUEUE_FACTORY) is not type
        or _KQUEUE_FACTORY.__module__ != "select"
        or _KQUEUE_FACTORY.__name__ != "kqueue"
        or getattr(select, "kqueue", None) is not _KQUEUE_FACTORY
        or type(queue) is not _KQUEUE_FACTORY
    ):
        return None
    try:
        descriptor = queue.fileno()
    except (OSError, TypeError, ValueError, OverflowError):
        return None
    if type(descriptor) is int and 0 <= descriptor <= 2 ** 31 - 1:
        return descriptor
    return None


def _register(queue, descriptor, pid):
    if descriptor is not None:
        result = native_metrics.call("ccc_exit_register", descriptor, pid, pid)
        if result is not None:
            if type(result) is not int or result not in (-2, -1, 0):
                raise OSError("native exit registration returned an unexpected result")
            if result == 0:
                return True
            if result == -2:
                return False
    change = select.kevent(
        pid,
        filter=select.KQ_FILTER_PROC,
        flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
        fflags=select.KQ_NOTE_EXIT,
    )
    try:
        queue.control([change], 0)
    except ProcessLookupError:
        return False
    return True


def _native_exits(queue, registered):
    """Return consumed leader exits, or None before any native consumption."""
    if sys.platform != "darwin" or not 1 <= len(registered) <= 8:
        return None
    leaders = tuple(registered)
    if any(type(pid) is not int or not 2 <= pid <= 2 ** 31 - 1 for pid in leaders):
        return None
    fileno = getattr(queue, "fileno", None)
    if not callable(fileno):
        return None
    try:
        descriptor = fileno()
    except (OSError, TypeError, ValueError, OverflowError):
        return None
    if type(descriptor) is not int or not 0 <= descriptor <= 2 ** 31 - 1:
        return None
    if len(leaders) <= 2:
        mask = native_metrics.call(
            "ccc_exit_wait", descriptor, leaders[0],
            leaders[1] if len(leaders) == 2 else -1,
        )
    else:
        mask = native_metrics.call(
            "ccc_exit_many", descriptor, *leaders,
            *([-1] * (8 - len(leaders))),
        )
    if mask is None or mask == -1:
        return None
    if type(mask) is not int or not 0 < mask < 1 << len(leaders):
        # kevent has consumed notifications: falling back could lose an exit.
        raise OSError("native exit wait consumed an unexpected event")
    return [pid for index, pid in enumerate(leaders) if mask & (1 << index)]


def wait_exit(pids, outstanding):
    """Return whether the host reports no outstanding locks or groups.

    Leader exits only trigger predicate checks: descendants may remain after
    every registered leader has exited. False tells the host to keep held.
    """
    if type(pids) is not list:
        raise ValueError("pids must be a list of distinct integer PIDs > 1")
    if any(type(pid) is not int or pid <= 1 for pid in pids):
        raise ValueError("each PID must be an integer > 1, excluding bool")
    if len(set(pids)) != len(pids):
        raise ValueError("PIDs must be distinct")

    if not outstanding():
        return True

    if sys.platform == "linux":
        from linux_events import wait_exit as linux_exit
        return linux_exit(pids, outstanding)
    with closing(select.kqueue()) as queue:
        registered = set()
        descriptor = _native_queue(queue, pids)
        for pid in pids:
            if _register(queue, descriptor, pid):
                registered.add(pid)

        # Registration can race with exits, so check before blocking.
        clear = not outstanding()
        while registered and not clear:
            exited = _native_exits(queue, registered)
            if exited is None:
                events = queue.control(None, len(registered))
                exited = [event.ident for event in events]
            registered.difference_update(exited)
            clear = not outstanding()
        return clear
