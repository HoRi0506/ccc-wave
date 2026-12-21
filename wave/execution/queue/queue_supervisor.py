"""The owning CLI alone may admit work. A disposable waiter only signals readiness."""
from pathlib import Path
import subprocess
import sys

from completion import locked
from plan import load, require
from resume_ticket import eligible


def await_slot(parent, ticket, head):
    from addition_queue import waiting
    script = Path(__file__).with_name('queue_waiter.py')
    for attempt in range(2):
        with subprocess.Popen([sys.executable, '-EsB', str(script), str(parent)],
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL) as child:
            try:
                child.stdin.write((ticket + '\n').encode('ascii'))
                child.stdin.flush()
            except BrokenPipeError:
                pass
            print('queue waiter', child.pid, file=sys.stderr, flush=True)
            status = child.wait()
        if status == 0:
            return
        with locked(parent):
            require(eligible(status, ticket, waiting(parent), attempt)
                    and not (parent/'STOP').exists()
                    and not (parent/'finished.json').exists()
                    and load(parent/'reserved.json') == head,
                    'waiter stopped; inspect queue before resuming')
        print('queue waiter reconnecting', file=sys.stderr, flush=True)
