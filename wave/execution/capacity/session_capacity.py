"""Share optional parallel slots across local CCC code sessions."""
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
from threading import local

from runner_lock import exclusive

_owned = local()


def parallel_limit():
    """Return the static CPU ceiling, constrained by explicit user caps.

    An absent parallel limit allows three workers automatically. Only an exact
    '3' preserves that ceiling when either optional setting is present. Live
    memory pressure is handled separately by execution capacity probes.
    """
    configured = os.environ.get('CCC_PARALLEL_LIMIT')
    budget = os.environ.get('CCC_SUBSCRIPTION_SLOTS')
    if configured not in (None, '3') or budget not in (None, '3'):
        return 2
    return 3 if (os.cpu_count() or 1) >= 3 else 2


def _directory(name):
    folder = Path.home() / 'Library/Application Support/CCC' / name
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = folder.lstat()
    if folder.is_symlink() or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise PermissionError('unsafe slot directory')
    return folder


@contextmanager
def extra_slot():
    """Acquire the first extra permit, or an opted-in nested third permit.

    Each nested grant retains ownership of the first lock, even if its original
    context exits first. Acquisition never waits; the kernel handles process exit.
    """
    state = getattr(_owned, 'state', None)
    third = state is not None
    if third and (state['third'] or parallel_limit() != 3):
        yield False
        return
    with ExitStack() as permit:
        try:
            name = 'parallel-slot-third' if third else 'parallel-slot'
            permit.enter_context(exclusive(_directory(name)))
        except OSError:
            # Busy or unsafe storage refuses optional capacity, as before.
            yield False
            return
        if third:
            state['third'] = True
        else:
            state = dict(stack=permit.pop_all(), users=0, third=False)
            _owned.state = state
        state['users'] += 1
        try:
            yield True
        finally:
            try:
                # Release the third lock before dropping its first-lock reference.
                permit.close()
            finally:
                if third:
                    state['third'] = False
                state['users'] -= 1
                if not state['users']:
                    _owned.state = None
                    state['stack'].close()
