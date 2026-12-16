"""One live owner for each waiting assignment, released by process exit."""
from contextlib import ExitStack
import os

from plan import load, require, save
from queue_claim import claimable
from runner_lock import busy, exclusive


def lease(parent, ticket, head, pending, resume):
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
    require(claimable('resume' if resume else 'queue', present, busy(path)),
            'queue owner still active')
    with ExitStack() as guard:
        guard.enter_context(exclusive(path))
        require(not os.path.lexists(path/'admitted.json'), 'assignment already admitted')
        record = path / 'head.json'
        if not resume and not os.path.lexists(record):
            save(record, head)
        require(load(record) == head, 'queue parent changed')
        return guard.pop_all()
