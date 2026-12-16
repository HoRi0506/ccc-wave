"""Wait for process-group leaders to exit without polling."""

from contextlib import closing
import select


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

    import sys
    if sys.platform == "linux":
        from linux_events import wait_exit as linux_exit
        return linux_exit(pids, outstanding)
    with closing(select.kqueue()) as queue:
        registered = set()
        for pid in pids:
            change = select.kevent(
                pid,
                filter=select.KQ_FILTER_PROC,
                flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                fflags=select.KQ_NOTE_EXIT,
            )
            try:
                queue.control([change], 0)
            except ProcessLookupError:
                continue
            registered.add(pid)

        # Registration can race with exits, so check before blocking.
        clear = not outstanding()
        while registered and not clear:
            events = queue.control(None, len(registered))
            registered.difference_update(event.ident for event in events)
            clear = not outstanding()
        return clear
