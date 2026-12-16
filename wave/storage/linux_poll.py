"""CCC orchestrator decision support."""

POLLIN = 1
POLLERR = 8
POLLHUP = 16
VALID_MASK = POLLIN | POLLERR | POLLHUP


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
