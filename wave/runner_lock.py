"""Exclusive nonblocking runner lock on folder/'.runner.lock' (Python 3.9, stdlib)."""
import contextlib
import errno
import fcntl
import os
import stat

__all__ = ["LOCK_NAME", "exclusive", "busy"]

LOCK_NAME = ".runner.lock"

_BASE_FLAGS = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)


def _lock_path(folder):
    return os.path.join(os.fspath(folder), LOCK_NAME)


def _validate(fd, path):
    """Raise OSError unless fd is a private, single-link regular file owned by euid."""
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):
        raise OSError(errno.EINVAL, "lock file is not a regular file", path)
    if st.st_uid != os.geteuid():
        raise PermissionError(errno.EPERM, "lock file not owned by effective user", path)
    if st.st_mode & 0o077:
        raise PermissionError(errno.EPERM, "lock file has group or other permissions", path)
    if st.st_nlink != 1:
        raise OSError(errno.EMLINK, "lock file has multiple hard links", path)


def _open_validated(path, create):
    flags = _BASE_FLAGS | (os.O_CREAT if create else 0)
    fd = os.open(path, flags, 0o600)
    try:
        _validate(fd, path)
    except BaseException:
        os.close(fd)
        raise
    return fd


@contextlib.contextmanager
def exclusive(folder):
    """Hold an exclusive nonblocking flock while the body runs; yields None.

    Raises BlockingIOError if the lock is held elsewhere (including by another
    open in this same process) and OSError if the lock file is invalid.
    """
    path = _lock_path(folder)
    fd = _open_validated(path, create=True)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield None
    finally:
        os.close(fd)


def busy(folder):
    """Return True only if the lock is currently held; False if absent or free.

    Never creates the lock file. Invalid lock files raise OSError.
    """
    path = _lock_path(folder)
    try:
        fd = _open_validated(path, create=False)
    except FileNotFoundError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)
