"""Permanent lock files whose leases can be inherited through pass_fds."""

import errno
import fcntl
import os
import re
import stat
import uuid
from contextlib import contextmanager


_NAME = re.compile(r"\.child-[0-9a-f]{32}\.lock")
_OPEN_FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK


def _validate(fd, path):
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_mode & 0o077
            or info.st_uid != os.geteuid()):
        raise OSError(errno.EINVAL, "Invalid child lock file", os.fspath(path))


@contextmanager
def lease(folder):
    """Yield an exclusively locked fd; closing preserves inherited leases."""
    path = folder / (".child-" + uuid.uuid4().hex + ".lock")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | _OPEN_FLAGS,
                 0o600)
    try:
        os.set_inheritable(fd, False)
        os.fchmod(fd, 0o600)
        _validate(fd, path)
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd
    finally:
        os.close(fd)


def _child_count(width, mask):
    """Check the optional native count against a Python 3.9 bit sum."""
    expected = sum((mask >> index) & 1 for index in range(width))
    try:
        from native_metrics import call
        result = call("ccc_child_count", width, mask)
    except Exception:
        return expected
    return result if type(result) is int and result == expected else expected


def remaining(folder):
    """Count exclusive leases using mutually compatible shared probes."""
    count = 0
    width = 0
    mask = 0
    with os.scandir(folder) as entries:
        for entry in entries:
            if _NAME.fullmatch(entry.name) is None:
                continue
            path = folder / entry.name
            fd = os.open(path, os.O_RDONLY | _OPEN_FLAGS)
            try:
                _validate(fd, path)
                locked = 0
                try:
                    fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except OSError as error:
                    if error.errno not in (errno.EACCES, errno.EAGAIN):
                        raise
                    locked = 1
            finally:
                os.close(fd)
            mask |= locked << width
            width += 1
            if width == 32:
                count += _child_count(width, mask)
                width = 0
                mask = 0
    if width:
        count += _child_count(width, mask)
    return count
