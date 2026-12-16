"""Acquire read-only advisory locks on private build ownership markers."""

import fcntl
import os
import stat


def _validate_marker(metadata):
    if not stat.S_ISREG(metadata.st_mode):
        raise OSError("Build ownership marker must be a regular file")
    if metadata.st_uid != os.geteuid():
        raise OSError("Build ownership marker must belong to the effective user")
    if metadata.st_nlink != 1:
        raise OSError("Build ownership marker must have exactly one hard link")


def acquire(root, exclusive=False):
    """Return a binary file holding a nonblocking shared or exclusive lease."""
    marker = root / ".ccc-owned"
    descriptor = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        opened = os.fstat(descriptor)
        _validate_marker(opened)
        lock_mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        fcntl.flock(descriptor, lock_mode | fcntl.LOCK_NB)
        current = os.lstat(marker)
        if (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino):
            raise OSError("Build ownership marker changed while acquiring lease")
        _validate_marker(current)
        return os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise
