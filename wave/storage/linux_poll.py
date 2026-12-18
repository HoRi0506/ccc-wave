"""CCC orchestrator decision support."""

import native_metrics

POLLIN = 1
POLLERR = 8
POLLHUP = 16
VALID_MASK = POLLIN | POLLERR | POLLHUP
_MAX_FD = 2 ** 31 - 1
_MAX_I64 = 2 ** 63 - 1


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_event(event, directory, owner, processes):
    if not isinstance(event, tuple) or len(event) != 2:
        raise ValueError("event must be an (fd, mask) tuple")
    fd, mask = event
    if not _is_int(fd) or not _is_int(mask):
        raise ValueError("fd and mask must be integers")
    if mask <= 0 or mask & ~VALID_MASK:
        raise ValueError("invalid poll mask")
    if directory is not None and fd == directory:
        if mask != POLLIN:
            raise ValueError("directory accepts only POLLIN")
    elif not (owner is not None and fd == owner) and fd not in processes:
        raise ValueError("unknown fd")


def _native_fd(value):
    return type(value) is int and 0 <= value <= _MAX_FD


def _native_roles(events, directory, owner, processes):
    """Use the optional scalar export only for plain, validated inputs."""
    if type(events) is not list or type(processes) is not dict:
        return None
    if directory is not None and not _native_fd(directory):
        return None
    if owner is not None and not _native_fd(owner):
        return None
    if any(not _native_fd(fd) for fd in processes):
        return None
    for event in events:
        if type(event) is not tuple or not _native_fd(event[0]):
            return None
        if type(event[1]) is not int or not 0 < event[1] <= _MAX_I64:
            return None
    try:
        functions = native_metrics._load() or {}
        fn = functions.get("ccc_poll_event")
        if not callable(fn):
            return None
        roles = []
        for fd, mask in events:
            known = int(fd in processes)
            if directory is not None and fd == directory:
                expected = 1
            elif owner is not None and fd == owner:
                expected = 2
            else:
                expected = 3 if known else 0
            role = fn(
                fd, mask,
                -1 if directory is None else directory,
                -1 if owner is None else owner,
                known,
            )
            if type(role) is not int or role != expected:
                return None
            roles.append(role)
        return roles
    except Exception:
        return None


def classify(events, directory, owner, processes):
    """Classify poll results.

    Return (directory_ready, ready_pids) with pids in event order.
    Raise ValueError for invalid input and BrokenPipeError when the
    owner fd reports an event. Inputs are never mutated.
    """
    if not isinstance(events, list) or not events:
        raise ValueError("events must be a nonempty list")
    if directory is not None and not _is_int(directory):
        raise ValueError("directory must be an integer fd or None")
    if owner is not None and not _is_int(owner):
        raise ValueError("owner must be an integer fd or None")
    if directory is not None and directory == owner:
        raise ValueError("directory and owner must be distinct")
    for event in events:
        _validate_event(event, directory, owner, processes)

    roles = _native_roles(events, directory, owner, processes)
    if roles is not None:
        if 2 in roles:
            raise BrokenPipeError("owner fd closed")
        return 1 in roles, [
            processes[fd]
            for (fd, _mask), role in zip(events, roles)
            if role == 3
        ]

    directory_ready = False
    ready_pids = []
    for fd, _mask in events:
        if owner is not None and fd == owner:
            raise BrokenPipeError("owner fd closed")
        if directory is not None and fd == directory:
            directory_ready = True
        else:
            ready_pids.append(processes[fd])
    return directory_ready, ready_pids
