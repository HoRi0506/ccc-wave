"""Bind a provider process group and inherited lease to one private Wave run."""
from contextlib import contextmanager
from contextvars import ContextVar
import os
import subprocess

from child_hold import lease, remaining
from plan import save, load, require

_run = ContextVar('wave_child_run', default=None)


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
    try:
        os.killpg(group,0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def outstanding(folder):
    return bool(remaining(folder)) or any(group_exists(pid) for pid in groups(folder))


def groups(folder):
    for path in folder.glob('.provider-*.json'):
        group = load(path)['group']
        require(type(group) is int and group>1 and path.name==f'.provider-{group}.json',
                'invalid provider group')
        yield group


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
    if sys.platform.startswith("linux") and leaders:
        for delay in (0.01, 0.02, 0.04, 0.08, 0.16):
            if not state.get("children_remaining"):
                break
            time.sleep(delay)
            state = recover(folder)
    return state


def sent():
    tracked = _run.get()
    if tracked is not None:
        from call_counts import mark
        mark(*tracked, 'sent')
        from run_resources import sample
        sample()
