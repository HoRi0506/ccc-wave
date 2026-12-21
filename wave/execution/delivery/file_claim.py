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


def _declared_creates(plan, paths):
    creates = []
    for task in plan['tasks']:
        if 'create' not in task:
            continue
        names = task['create']
        if ('workbench' in plan or not isinstance(names, list) or not names
                or not all(isinstance(name, str) for name in names)):
            raise ValueError(_INVALID)
        if len(set(names)) != len(names) or any(name not in task['files'] for name in names):
            raise ValueError(_INVALID)
        creates.extend(names)
    if creates:
        declared, prefixes = set(), {}
        for path in paths:
            parts = tuple(path.split('/'))
            folded = tuple(part.casefold() for part in parts)
            if folded in declared:
                raise ValueError(_INVALID)
            declared.add(folded)
            for depth in range(1, len(parts) + 1):
                if prefixes.setdefault(folded[:depth], parts[:depth]) != parts[:depth]:
                    raise ValueError(_INVALID)
        for parts in declared:
            if any(parts[:depth] in declared for depth in range(1, len(parts))):
                raise ValueError(_INVALID)
    return set(creates)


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


def _check_create(root_fd, path):
    parts = path.split('/')
    common = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_DIRECTORY
    with ExitStack() as parents:
        parent_fd = root_fd
        for index, part in enumerate(parts):
            if any(name != part and name.casefold() == part.casefold()
                   for name in os.listdir(parent_fd)):
                raise ValueError(_INVALID)
            if index == len(parts) - 1:
                try:
                    os.stat(part, dir_fd=parent_fd, follow_symlinks=False)
                except FileNotFoundError:
                    return
                raise ValueError(_INVALID)
            try:
                parent_fd = os.open(part, common, dir_fd=parent_fd)
            except FileNotFoundError:
                return
            parents.callback(os.close, parent_fd)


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
    creates = _declared_creates(plan, paths)
    with ExitStack() as held:
        try:
            # Root is trusted; its ancestors may include macOS's /tmp symlink.
            root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            held.callback(os.close, root_fd)
            if creates:
                _lock(root_fd)
            inodes = set()
            for path in paths:
                if path in creates:
                    _check_create(root_fd, path)
                    continue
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
