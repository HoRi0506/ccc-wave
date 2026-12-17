"""Active CCC task file claims."""

import errno
import fcntl
import os
import stat
from contextlib import ExitStack, contextmanager


_MAX_FILES = 64
_CONFLICT = "file claim conflict"
_INVALID = "invalid file claim input"


def _declared_files(plan):
    root = plan.get("root")
    tasks = plan.get("tasks")
    if (not isinstance(root, str) or not os.path.isabs(root)
            or "\x00" in root or not isinstance(tasks, list)):
        raise ValueError(_INVALID)

    paths = []
    for task in tasks:
        if not isinstance(task, dict):
            raise ValueError(_INVALID)
        files = task.get("files")
        if not isinstance(files, list) or len(paths) + len(files) > _MAX_FILES:
            raise ValueError(_INVALID)
        for path in files:
            if (not isinstance(path, str) or not path
                    or os.path.isabs(path) or "\x00" in path
                    or any(part in ("", ".", "..") for part in path.split("/"))):
                raise ValueError(_INVALID)
            paths.append(path)
    return root, sorted(paths)


def _open_file(root_fd, path):
    parts = path.split("/")
    common = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    with ExitStack() as parents:
        parent_fd = root_fd
        for part in parts[:-1]:
            parent_fd = os.open(
                part, common | os.O_DIRECTORY, dir_fd=parent_fd
            )
            parents.callback(os.close, parent_fd)
        return os.open(
            parts[-1], common | os.O_NONBLOCK, dir_fd=parent_fd
        )


def _lock(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        if error.errno in (errno.EACCES, errno.EAGAIN):
            raise ValueError(_CONFLICT) from None
        raise


@contextmanager
def claim(plan, phase):
    """Hold advisory claims for the active code execution phase."""
    if not isinstance(plan, dict):
        raise ValueError(_INVALID)
    if plan.get("mode") != "code" or phase not in ("go", "integration"):
        yield
        return

    root, paths = _declared_files(plan)
    with ExitStack() as held:
        try:
            # Root is trusted; its ancestors may include macOS's /tmp symlink.
            root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            held.callback(os.close, root_fd)
            inodes = set()
            for path in paths:
                fd = _open_file(root_fd, path)
                held.callback(os.close, fd)
                info = os.fstat(fd)
                inode = (info.st_dev, info.st_ino)
                if not stat.S_ISREG(info.st_mode) or inode in inodes:
                    raise ValueError(_INVALID)
                inodes.add(inode)
                _lock(fd)
        except OSError:
            raise ValueError(_INVALID) from None

        # Caller exceptions propagate unchanged; closing descriptors releases locks.
        yield
