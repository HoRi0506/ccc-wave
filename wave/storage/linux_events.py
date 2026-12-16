"""Linux directory changes and process exits. No elapsed-time success inference."""
from contextlib import contextmanager, ExitStack
import ctypes
import os
import select

from linux_inotify import removed
from linux_poll import classify


def _checked(fd):
    if fd < 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    return fd


@contextmanager
def watch(paths=(), owner=None, pids=()):
    poller = select.poll()
    directory = None
    processes = {}
    with ExitStack() as stack:
        if paths:
            libc = ctypes.CDLL(None, use_errno=True)
            directory = _checked(libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK))
            stack.callback(os.close, directory)
            # Directory only, no symlinks. Observe writes, moves, creates and deletes.
            mask = 0x03000000 | 0x0fce
            for path in paths:
                _checked(libc.inotify_add_watch(directory, os.fsencode(path), mask))
            poller.register(directory, select.POLLIN)
        if owner is not None:
            poller.register(owner, select.POLLIN)
        for pid in pids:
            try:
                fd = os.pidfd_open(pid)
            except ProcessLookupError:
                continue
            stack.callback(os.close, fd)
            processes[fd] = pid
            poller.register(fd, select.POLLIN)

        def wait():
            if not processes and directory is None:
                return []
            changed, exited = classify(poller.poll(), directory, owner, processes)
            if changed and removed(os.read(directory, 65536)):
                raise ValueError('directory changed or event stream lost')
            for fd, pid in list(processes.items()):
                if pid in exited:
                    poller.unregister(fd)
                    del processes[fd]
            return exited

        yield wait


def wait_exit(pids, outstanding):
    with watch(pids=pids) as wait:
        while outstanding():
            if not wait():
                return not outstanding()
        return True


def wait_run(folder, after, snapshot):
    from runner_state import marker
    from plan import require
    while True:
        record = marker(folder)
        with watch([folder], pids=[record['pid']] if record else []) as wait:
            current = snapshot(folder)
            if after is None:
                if current['runner'] != 'running':
                    return current
            else:
                require(after <= current['seq'], 'sequence from another run')
                if current['seq'] > after or current['result'] in ('verified','anchor'):
                    return current
            if marker(folder) == record:
                wait()
