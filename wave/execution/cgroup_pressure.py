"""Read host-visible v2 limits without following symlinks or escaping the mount."""
import os

from cgroup_path import ancestors
from container_memory import remaining
from memory_limit import capacity


def _read(directory, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        raw = os.read(fd, 65)
        return raw.decode('ascii') if len(raw) <= 64 else None
    finally:
        os.close(fd)


def constrained(root, membership):
    try:
        with membership.open('rb') as stream:
            raw = stream.read(8193)
        levels = ancestors(os.fsdecode(raw)) if len(raw) <= 8192 else []
    except OSError:
        levels = []
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    try:
        directory = os.open(root, flags)
    except OSError:
        return False
    try:
        for level in reversed(levels or ['']):
            if level:
                try:
                    child = os.open(level.rsplit('/',1)[-1], flags, dir_fd=directory)
                except OSError:
                    break
                os.close(directory)
                directory = child
            try:
                free = remaining(_read(directory,'memory.max'), _read(directory,'memory.current'))
            except (OSError, UnicodeError):
                continue
            if capacity(None, *free) == 1:
                return True
        return False
    finally:
        os.close(directory)
