"""One live owner for each waiting assignment, released by process exit."""
from contextlib import ExitStack
import os
import re
import secrets

from completion import locked, persist
from queue_recovery import classify

from plan import load, require, save
from queue_claim import claimable
from runner_lock import busy, exclusive


def lease(parent, ticket, head, pending, resume, watch_id=None):
    # Called under the admission lock. Only the validated snapshot digest
    # contributes to the path. Nothing here can authorize a model call.
    path = parent / ('.queue-' + ticket)
    present = ticket in pending
    require(present == resume, 'expected a pending ticket for resume only')
    if not os.path.lexists(path):
        require(not resume, 'missing queue ownership record')
        path.mkdir(mode=0o700)
    info = path.lstat()
    require(path.is_dir() and not path.is_symlink() and info.st_uid == os.getuid()
            and not info.st_mode & 0o077, 'unsafe queue ownership record')
    if resume:
        require(state(parent, ticket, head, pending) == 'recoverable',
                'queue owner still active or record cannot be recovered')
    require(claimable('resume' if resume else 'queue', present, busy(path)),
            'queue owner still active')
    with ExitStack() as guard:
        guard.enter_context(exclusive(path))
        require(not os.path.lexists(path/'admitted.json'), 'assignment already admitted')
        record = path / 'head.json'
        if not resume and not os.path.lexists(record):
            save(record, head)
        require(load(record) == head, 'queue parent changed')
        watch = path/'watch.json'
        if watch_id is not None:
            require(re.fullmatch('[a-f0-9]{32}', watch_id), 'invalid queue watch')
            if resume:
                require(load(watch) == watch_id, 'queue registration changed')
        # Invalidate stale supervisors even on manual recovery.
        persist(path/'registration.json', dict(generation=secrets.token_hex(16),
                watcher=os.getppid() if watch_id and not resume else None))
        persist(watch, None if resume else watch_id)
        return guard.pop_all()


def state(parent, ticket, head, pending):
    path = parent / ('.queue-' + ticket)
    try:
        info = path.lstat()
        if path.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
            return 'hold'
        return classify(ticket in pending, busy(path), os.path.lexists(path/'admitted.json'),
                        load(path/'head.json') == head)
    except (OSError, ValueError):
        return 'hold'


def overview(parent):
    from addition_queue import waiting
    from session_scope import binding
    from completion import current
    from plan import digest
    from queue_display import reconcile
    from runner_state import observe
    with locked(parent):
        pending = waiting(parent)
        reconcile(parent, pending)
        states = ['hold'] * len(pending)
        if pending:
            snap = load(parent/'plan.json')
            head = digest(snap)
            try:
                current(parent, snap)
                if (binding(snap['plan'], parent) == snap['scope'] and snap['scope']['session']
                        and load(parent/'reserved.json') == head
                        and observe(parent) != 'interrupted'
                        and not any(os.path.lexists(parent/name)
                                    for name in ('STOP', 'finished.json', 'interrupted.json'))
                        and not any(r[3] in ('anchor','failed') for r in load(parent/'frame.json')['rows'])):
                    states = [state(parent, key, head, pending) for key in pending]
            except (OSError, ValueError):
                pass
        return dict(waiting=pending, queue_states=states)
