"""One execution owner per revision. Process IDs are notification hints only."""
from contextlib import contextmanager
import os
import select

from completion import current, persist
from plan import digest, load, require
from runner_lock import busy, exclusive

try:
    from native_metrics import call as _native_call
except ImportError:
    _native_call = None

MARKER = 'runner.json'
_IDLE, _RUNNING, _INTERRUPTED = range(3)
_STATES = ('idle', 'running', 'interrupted')


def marker(folder):
    try:
        (folder/MARKER).lstat()
    except FileNotFoundError:
        return None
    try:
        data = load(folder/MARKER)
    except (ValueError, FileNotFoundError):
        if not os.path.lexists(folder/MARKER):
            return None
        raise
    require(type(data['pid']) is int and data['pid'] > 0, 'invalid runner')
    return data


@contextmanager
def owner(folder, snap, phase):
    from file_claim import claim
    with exclusive(folder), claim(snap['plan'], phase):
        current(folder,snap)
        require(not marker(folder) and not (folder/'interrupted.json').exists(),
                'interrupted runner; recover before replanning')
        persist(folder/MARKER,dict(pid=os.getpid(),head=digest(snap),phase=phase))
        from discovery import remember
        entry = remember(folder, snap)
        try:
            yield
        finally:
            (folder/MARKER).unlink()
            if entry:
                try:
                    entry.unlink(missing_ok=True)
                except OSError:
                    pass


def _status(expected, present, held, same):
    """Name a state. A native code counts only if it equals the host decision."""
    code = None
    if _native_call is not None:
        try:
            code = _native_call('ccc_runner_status', present, held, same)
        except Exception:
            code = None  # Native is optional; the host decision below still applies.
    return _STATES[code if type(code) is int and code == expected else expected]


def observe(folder, queue=None):
    record = marker(folder)
    if record is None:
        return _status(_IDLE, 0, 0, 0)
    if queue is not None:
        watch = select.kevent(record['pid'],filter=select.KQ_FILTER_PROC,
                              flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                              fflags=select.KQ_NOTE_EXIT)
        try:
            queue.control([watch],0,0)
        except (ProcessLookupError,PermissionError):
            if busy(folder) and marker(folder)==record:
                raise ValueError('cannot observe active runner')
    # The kernel releases flock on process exit, even after an unhandled kill.
    # Check again after registration, including the already-exited PID case.
    if busy(folder):
        return _status(_RUNNING, 1, 1, 0)
    same = marker(folder)==record
    return _status(_INTERRUPTED if same else _IDLE, 1, 0, int(same))


def reclaim(folder):
    """Convert an abandoned attempt to a held revision. Never dispatch or resume."""
    from completion import locked
    from recovery import identity
    from session_scope import binding
    from flow import budget
    from peers import Peers
    if marker(folder) is None:
        return
    with exclusive(folder), locked(folder):
        record = marker(folder)
        if record is None:
            return
        snap = load(folder/'plan.json')
        root, number = identity(folder,snap)
        current(folder,snap)
        require(record['head']==digest(snap) and record['phase'] in ('ready','go','integration')
                and snap['scope']['session'] and snap['scope']==binding(snap['plan'],folder),
                'runner scope mismatch')
        require(not any(os.path.lexists(p/'STOP') for p in (root,folder))
                and not os.path.lexists(folder/'finished.json'), 'stopped or finished')
        if (folder/'frame.json').exists():
            frame = load(folder/'frame.json')
            require(frame['revision']==number and not frame['demo']
                    and not any(r[0]=='result' and r[3]=='verified' for r in frame['rows']),
                    'unexpected runner frame')
        peers = Peers(folder,snap['images'],budget(snap['plan'],snap['roles']))
        from child_watch import outstanding
        from lane_order import exit_code
        peers.live.data['pulse']['interruption'] = exit_code(True,outstanding(folder))
        peers.reason = 'unknown'
        peers.event('result','anchor')
        os.replace(folder/MARKER,folder/'interrupted.json')
