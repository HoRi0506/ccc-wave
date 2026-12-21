"""Linux cgroup memory hints with quiet rechecks; failures leave the caller's wait intact."""

import ctypes
import os
import select
import stat
import struct
from contextlib import contextmanager
from pathlib import Path

_ROOT = "/sys/fs/cgroup"
_NAMES = ("memory.high", "memory.max", "memory.events")
_CHANGE = 0x00000002 | 0x00000004 | 0x00000008
_INVALID = 0x00000400 | 0x00000800 | 0x00002000 | 0x00004000 | 0x00008000
_MASK = _CHANGE | 0x00000400 | 0x00000800 | 0x00002000
_EVENT = struct.Struct("=iIII")
_RECHECK_FIRST = 0.25
_RECHECK_MAX = 4.0


def _libc():
    # Resolve Linux symbols only when a Linux watch is actually requested.
    library = ctypes.CDLL(None, use_errno=True)
    library.inotify_init1.argtypes = [ctypes.c_int]
    library.inotify_init1.restype = ctypes.c_int
    library.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
    library.inotify_add_watch.restype = ctypes.c_int
    return library


def _error(operation):
    number = ctypes.get_errno()
    return OSError(number, f"{operation}: {os.strerror(number)}")


def _directory(base, relative):
    """Open each directory component without following symlinks."""
    parts = [] if relative in ("", ".") else relative.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("invalid relative cgroup path")
    flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    descriptor = os.dup(base)
    try:
        for part in parts:
            following = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = following
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _root():
    if not os.path.isabs(_ROOT):
        raise ValueError("cgroup root must be absolute")
    descriptor = os.open(
        "/", os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    )
    try:
        return _directory(descriptor, _ROOT[1:])
    finally:
        os.close(descriptor)


@contextmanager
def _watch(paths):
    library = _libc()
    descriptor = library.inotify_init1(os.O_CLOEXEC)
    if descriptor < 0:
        raise _error("inotify_init1")
    try:
        watches = set()
        root = _root()
        try:
            for relative in paths:
                folder = _directory(root, relative)
                try:
                    for name in _NAMES:
                        try:
                            target = os.open(
                                name,
                                os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC,
                                dir_fd=folder,
                            )
                        except FileNotFoundError:
                            # Controllers need not expose every memory file.
                            continue
                        try:
                            if not stat.S_ISREG(os.fstat(target).st_mode):
                                raise OSError("cgroup memory file is not regular")
                            # Follow only our own pinned descriptor, never a
                            # symlink supplied by a cgroup path or memory file.
                            watch = library.inotify_add_watch(
                                descriptor,
                                os.fsencode(f"/proc/self/fd/{target}"),
                                _MASK,
                            )
                            if watch < 0:
                                raise _error("inotify_add_watch")
                            watches.add(watch)
                        finally:
                            os.close(target)
                finally:
                    os.close(folder)
        finally:
            os.close(root)
        if not watches:
            raise OSError("no cgroup memory files can be watched")
        yield descriptor, watches
    finally:
        os.close(descriptor)


def _wait_event(descriptor, watches):
    data = os.read(descriptor, 65536)
    if not data:
        raise OSError("inotify EOF")
    offset = 0
    while offset < len(data):
        if len(data) - offset < _EVENT.size:
            raise OSError("truncated inotify header")
        watch, mask, _cookie, length = _EVENT.unpack_from(data, offset)
        offset += _EVENT.size + length
        if offset > len(data):
            raise OSError("truncated inotify event")
        if watch not in watches or mask & _INVALID or not mask & _CHANGE:
            raise OSError("cgroup memory watch invalidated")


def _wait_hint(descriptor, watches, interval):
    """Wait for a valid event or one quiet interval; return the next interval."""
    readable, _, _ = select.select([descriptor], [], [], interval)
    if not readable:
        return min(interval * 2, _RECHECK_MAX)
    _wait_event(descriptor, watches)
    return _RECHECK_FIRST


def wait_memory():
    from cgroup_path import ancestors
    import memory_pressure

    paths = ancestors(Path("/proc/self/cgroup").read_text(encoding="utf-8"))
    if not paths or len(paths) > 65:
        raise OSError("unsupported cgroup membership")
    # Register every available ancestor file before checking capacity, so a
    # change between registration and the check remains queued in the kernel.
    with _watch(paths) as (descriptor, watches):
        interval = _RECHECK_FIRST
        while True:
            capacity = memory_pressure.live_capacity()
            if capacity == 2:
                return
            if capacity != 1:
                raise OSError("memory capacity unavailable")
            # A memory.current drop need not generate an event, so silence only
            # leads to another capacity check. There is no overall deadline:
            # the parent owns this helper's lifetime and cancellation.
            interval = _wait_hint(descriptor, watches, interval)
