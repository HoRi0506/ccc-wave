"""Bind a provider process group and inherited lease to one private Wave run."""
from contextlib import contextmanager
from contextvars import ContextVar
import os
import subprocess
import sys

from plan import save, load, require

_run = ContextVar('wave_child_run', default=None)


def _child_lease(folder, operation):
    from native_metrics import _load

    functions = _load()
    function = functions.get('ccc_child_lease') if functions is not None else None
    if function is None:
        raise OSError('native child lease unavailable')
    data = bytes([operation]) + os.fsencode(folder.absolute())
    result = function(data, len(data))
    if type(result) is not int or result < 0:
        raise OSError('native child lease failed')
    return result


@contextmanager
def lease(folder):
    fd = _child_lease(folder, 1)
    try:
        yield fd
    finally:
        os.close(fd)


def remaining(folder):
    return _child_lease(folder, 2)


@contextmanager
def tracking(folder, ordinal=None):
    token = _run.set((folder, ordinal))
    try:
        yield
    finally:
        _run.reset(token)


@contextmanager
def launch(*args, **kwargs):
    folder = _run.get()
    if folder is None:
        with subprocess.Popen(*args, **kwargs) as proc:
            yield proc
        return
    require(kwargs.get('start_new_session') is True,'isolated process group required')
    folder, ordinal = folder
    with lease(folder) as fd:
        with subprocess.Popen(*args,pass_fds=(fd,),**kwargs) as proc:
            path = folder/f'.provider-{proc.pid}.json'
            save(path, dict(group=proc.pid))
            try:
                from call_counts import mark
                mark(folder, ordinal, "started")
                yield proc
            finally:
                if proc.returncode is not None and not group_exists(proc.pid):
                    path.unlink()


def group_exists(group):
    # Signal zero only checks existence. Never terminate a group based on saved IDs.
    if (type(group) is int and 1 < group <= 2 ** 31 - 1
            and (sys.platform.startswith('linux') or sys.platform == 'darwin')):
        try:
            from native_metrics import call
            result = call('ccc_group_exists', group)
        except Exception:
            pass
        else:
            if type(result) is int and result in (0, 1):
                return bool(result)
    try:
        os.killpg(group,0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def outstanding(folder):
    leases = remaining(folder)
    pending = bool(leases)
    live = False if pending else any(group_exists(pid) for pid in groups(folder))
    # Non-count values retain their original Python truthiness and evaluation order.
    if type(leases) is not int or not 0 <= leases <= 2 ** 63 - 1:
        return pending or live
    expected = int(leases > 0 or live)
    try:
        from native_metrics import call
        result = call("ccc_child_pending", leases, int(live))
    except Exception:
        return bool(expected)
    return bool(result) if type(result) is int and result == expected else bool(expected)


def groups(folder):
    for path in folder.glob('.provider-*.json'):
        group = load(path)['group']
        require(type(group) is int and group>1 and path.name==f'.provider-{group}.json',
                'invalid provider group')
        yield group


def _child_grace(linux_or_mac, had_leaders, remaining, index):
    """Validate the optional native decision against its bounded fallback."""
    flags = (linux_or_mac, had_leaders, remaining)
    if any(type(flag) is not int or flag not in (0, 1) for flag in flags):
        return -1
    if type(index) is not int or not 0 <= index <= 5:
        return -1
    expected = 0
    if all(flags) and index < 5:
        expected = (10, 20, 40, 80, 160)[index]
    try:
        from native_metrics import call
        result = call('ccc_child_grace', *flags, index)
    except Exception:
        return expected
    return result if type(result) is int and result == expected else expected


def await_children(folder):
    import sys
    import time
    from recovery import recover
    from exit_notice import wait_exit

    state = recover(folder)
    if not state.get("children_remaining"):
        return state
    leaders = [pid for pid in groups(folder) if group_exists(pid)]  # noqa: F821
    wait_exit(leaders, lambda: outstanding(folder))  # noqa: F821
    state = recover(folder)
    if leaders:
        for index in range(5):
            if not state.get("children_remaining"):
                break
            if not outstanding(folder):
                state = recover(folder)
                if not state.get("children_remaining"):
                    return state
            delay = _child_grace(
                int(sys.platform.startswith("linux") or sys.platform == "darwin"),
                1, 1, index,
            )
            if delay <= 0:
                break
            time.sleep(delay / 1000)
            state = recover(folder)
    return state


def sent():
    tracked = _run.get()
    if tracked is not None:
        from call_counts import mark
        mark(*tracked, 'sent')
        from run_resources import sample
        sample()
