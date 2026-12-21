"""One event-driven recovery of the original queue command, or collection of an already reviewed addition."""
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys

from plan import load, require


def recoverable(parent, watch_id):
    from queue_lease import overview
    report = overview(parent)
    for key, status in zip(report['waiting'], report['queue_states']):
        if status != 'recoverable':
            continue
        record = parent/('.queue-' + key)/'watch.json'
        try:
            if load(record) == watch_id:
                return True
        except (OSError, ValueError):
            continue
    return False


def supervise(args):
    import ccc_preview
    from controller import dispatch, private
    require(len(args) == 4, 'expected PLAN TABLE SHA PARENT_RUN')
    private(Path(args[-1]))
    watch_id = secrets.token_hex(16)
    command = [sys.executable, '-EsB', str(Path(ccc_preview.__file__).resolve()),
               'wave', 'queue-assigned', *args]
    with subprocess.Popen(command, env=dict(os.environ, CCC_QUEUE_WATCH=watch_id)) as owner:
        print('queue owner', owner.pid, file=sys.stderr, flush=True)
        status = owner.wait()
    if status != -signal.SIGKILL:
        return status if status >= 0 else 128 - status
    # Dispatch revalidates the full assignment, scope and sources. Under the
    # parent lock the lease must still match this exact watch generation.
    parent = Path(args[-1])
    if recoverable(parent, watch_id):
        ccc_preview.connect_viewer()
        result = dispatch(['resume-assigned', *args], watch_id=watch_id)
    else:
        from addition_resume import resume
        head = load(parent/'reserved.json')
        ccc_preview.connect_viewer()
        result = resume(parent, head, (watch_id, owner.pid))
    print(json.dumps(result, ensure_ascii=False))
    return 0
