"""Linux directory changes and process exits. No elapsed-time success inference."""
from contextlib import contextmanager, ExitStack
import ctypes
import errno
import os
import select
import sys
from types import BuiltinFunctionType

import native_metrics
from linux_inotify import removed
from linux_poll import classify

_PIDFD_OPEN = getattr(os, "pidfd_open", None)
_POLL_FACTORY = getattr(select, "poll", None)
_CDLL_FACTORY = ctypes.CDLL


def _raise_oserror(code):
    raise OSError(code, os.strerror(code))


def _checked(fd):
    if fd < 0:
        _raise_oserror(ctypes.get_errno())
    return fd


def _directory_backend():
    """Only an unchanged stdlib CDLL on Linux permits native directory calls."""
    if (
        sys.platform != "linux"
        or ctypes.CDLL is not _CDLL_FACTORY
        or type(_CDLL_FACTORY) is not type
        or _CDLL_FACTORY.__module__ != "ctypes"
        or _CDLL_FACTORY.__name__ != "CDLL"
        or getattr(ctypes.cdll, "_dlltype", None) is not _CDLL_FACTORY
    ):
        return None
    functions = native_metrics._load()
    return None if functions is None else functions.get("ccc_inotify_watch")


def _directory_call(native, path, fd):
    if native is None:
        return None
    result = native(path, len(path), fd)
    if result == -1:
        return None
    if result < -1:
        _raise_oserror(-result - 1)
    return result


def _native_sources():
    """Only real, unchanged factories establish borrowed pidfd provenance."""
    return (
        getattr(os, "pidfd_open", None) is _PIDFD_OPEN
        and getattr(select, "poll", None) is _POLL_FACTORY
        and type(_PIDFD_OPEN) is BuiltinFunctionType
        and type(_POLL_FACTORY) is BuiltinFunctionType
    )


def _can_register(pids):
    """Check factory identities independently of overridable wait guards."""
    return (
        sys.platform == "linux"
        and 1 <= len(pids) <= 8
        and all(type(pid) is int and 2 <= pid <= 2 ** 31 - 1 for pid in pids)
        and len(set(pids)) == len(pids)
        and getattr(os, "pidfd_open", None) is _PIDFD_OPEN
        and getattr(select, "poll", None) is _POLL_FACTORY
        and type(_PIDFD_OPEN) is BuiltinFunctionType
        and type(_POLL_FACTORY) is BuiltinFunctionType
        and _native_sources()
    )


def _release_registration(registration):
    native_metrics.call("ccc_exit_release", id(registration))


def _register_pid(stack, pid, native):
    if native:
        registration = object()
        token = id(registration)
        # Retaining the object prevents token reuse. Arm cleanup before any
        # native call, including interruption after Rust has acquired a pidfd.
        stack.callback(_release_registration, registration)
        released = native_metrics.call("ccc_exit_release", token)
        if type(released) is int and released == 0:
            result = native_metrics.call("ccc_exit_register", -1, pid, token)
            if result is not None:
                if type(result) is not int:
                    raise OSError("native exit registration returned an unexpected result")
                if result == -2:
                    return None
                if 0 <= result <= 2 ** 31 - 1:
                    return result
                if result != -1:
                    raise OSError("native exit registration returned an unexpected result")
    try:
        descriptor = os.pidfd_open(pid)
    except ProcessLookupError:
        return None
    except OSError as error:
        if (
            error.errno != errno.EINVAL
            or type(pid) is not int
            or not 2 <= pid <= 2 ** 31 - 1
        ):
            raise
        # A reaped leader can leave a live group but no process for pidfd_open.
        # Only an explicit missing-process result permits skipping this leader.
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return None
        except OSError:
            pass
        raise
    stack.callback(os.close, descriptor)
    return descriptor


def _native_events(processes):
    if not 1 <= len(processes) <= 8 or not _native_sources():
        return None
    descriptors = tuple(processes)
    if len(descriptors) <= 2:
        mask = native_metrics.call(
            "ccc_exit_wait", -1, descriptors[0],
            descriptors[1] if len(descriptors) == 2 else -1,
        )
    else:
        mask = native_metrics.call(
            "ccc_exit_many", -1, *descriptors,
            *([-1] * (8 - len(descriptors))),
        )
    if mask == -2:
        raise OSError("native exit wait consumed an unexpected event")
    if type(mask) is not int or not 0 < mask < 1 << len(descriptors):
        return None
    # Native poll accepts POLLIN/ERR/HUP only. Keep classification and
    # unregistering in Python, using equivalent readiness notifications.
    return [
        (fd, select.POLLIN)
        for index, fd in enumerate(descriptors) if mask & (1 << index)
    ]


@contextmanager
def watch(paths=(), owner=None, pids=()):
    poller = select.poll()
    directory = None
    processes = {}
    with ExitStack() as stack:
        if paths:
            libc = ctypes.CDLL(None, use_errno=True)
            native_watch = _directory_backend()
            directory = _directory_call(native_watch, b"", -1)
            if directory is None:
                native_watch = None
                directory = _checked(libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK))
            stack.callback(os.close, directory)
            # Directory only, no symlinks. Observe writes, moves, creates and deletes.
            mask = 0x03000000 | 0x0fce
            for path in paths:
                encoded = os.fsencode(path)
                result = _directory_call(native_watch, encoded, directory)
                if result is None:
                    _checked(libc.inotify_add_watch(directory, encoded, mask))
            poller.register(directory, select.POLLIN)
        if owner is not None:
            poller.register(owner, select.POLLIN)
        pids = tuple(pids)
        native = directory is None and owner is None and _can_register(pids)
        for pid in pids:
            fd = _register_pid(stack, pid, native)
            if fd is None:
                continue
            processes[fd] = pid
            poller.register(fd, select.POLLIN)

        def wait():
            if not processes and directory is None:
                return []
            events = (
                _native_events(processes)
                if directory is None and owner is None else None
            )
            if events is None:
                events = poller.poll()
            changed, exited = classify(events, directory, owner, processes)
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
