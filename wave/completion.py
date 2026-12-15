"""Reconcile one immutable completion with its matching local viewer frame."""
import fcntl
import os
import tempfile
from contextlib import contextmanager

from plan import encode, load, require
from recovery import identity


@contextmanager
def locked(folder):
    fd = os.open(folder, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def current(folder, snap):
    base, revision = identity(folder, snap)
    require(not os.path.lexists(base/f'revision-{revision+1}'), 'request already revised')


def persist(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        try:
            output.write(encode(data))
            output.flush()
            os.replace(output.name, path)
        finally:
            if os.path.exists(output.name):
                os.unlink(output.name)


def project(peers, status):
    from delivery import deliver
    live = peers.live
    frame = load(peers.frame)
    if frame.get('session') and not live.socket:
        live.data.update(id=frame['id'], session=frame['session'])
    if any(frame.get(k) != live.data.get(k) for k in ('id','revision','session','demo')):
        # Offline runs have no endpoint pseudonym until they first connect.
        if frame.get('session') or frame.get('demo') or frame['revision'] != live.data['revision']:
            return 'conflict'
    rows = [r for r in live.data['rows'] if r[0]=='result']
    require(len(rows)==1 and rows[0][3] in ('running',status), 'conflicting result status')
    if rows[0][3] != status:
        from ccc_diagnostics import event
        event('result', status, live.data['id'], live.data['revision'])
        live.data['seq'] += 1
        rows[0][3] = status
    from pulse import update, wire
    update(live.data, 'none' if status=='verified' else None)
    persist(peers.frame, live.data)
    if 'deps' in live.data.get('pulse', {}) and live.supports_pulse != 6:
        return 'pending'
    with wire(live):
        return deliver(live)


def sync(folder, finish):
    receipt = load(folder/'finished.json')
    require(isinstance(receipt,dict) and set(receipt)=={'head','result','status'},
            'invalid completion')
    return finish(folder, receipt['head'], receipt['result'], receipt['status'])
