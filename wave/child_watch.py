"""Bind a provider process group and inherited lease to one private Wave run."""
from contextlib import contextmanager
from contextvars import ContextVar
import os
import subprocess

from child_hold import lease, remaining
from plan import save, load, require

_run = ContextVar('wave_child_run', default=None)


@contextmanager
def tracking(folder):
    token = _run.set(folder)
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
    with lease(folder) as fd:
        with subprocess.Popen(*args,pass_fds=(fd,),**kwargs) as proc:
            path = folder/f'.provider-{proc.pid}.json'
            save(path, dict(group=proc.pid))
            try:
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
    if remaining(folder):
        return True
    for path in folder.glob('.provider-*.json'):
        group = load(path)['group']
        require(type(group) is int and group>1 and path.name==f'.provider-{group}.json',
                'invalid provider group')
        if group_exists(group):
            return True
    return False
