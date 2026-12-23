"""Two independent queues and four real Pyright processes per condition."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Event, Lock
from time import monotonic
from unittest.mock import patch

from lsp_memory import rss


def exercise(server, shared):
    import language
    import lsp_client
    try:
        from queue_host import run_ready
    except ModuleNotFoundError as error:
        if error.name != 'queue_host':
            raise
        from ready_queue import run_ready
    from session_capacity import extra_slot

    project = Path(__file__).resolve().parents[2]/'wave/usage'
    children, samples = [], []
    lock = Lock()
    first = 3 if shared else 4
    gate = Barrier(first, action=lambda: samples.append(rss()))

    class Observed(lsp_client.Client):
        def __init__(self, proc):
            super().__init__(proc)
            with lock:
                children.append(proc)
                self.ordinal = len(children)

        def call(self, method, params):
            if method == 'shutdown' and self.ordinal <= first:
                gate.wait(timeout=35)
            return super().call(method, params)

    def lookup(lane, inputs):
        row = language.query(project,'provider_cache.py','definition',5,29,
                             env=dict(os.environ), server=server)
        assert row['engine'] == 'lsp' and 'call_cost.py' in json.dumps(row['result'])
        return lane

    def queue():
        return run_ready({1: (), 2: ()}, {}, lookup, Event(),
                         slot=extra_slot if shared else None)

    start = monotonic()
    with patch.object(lsp_client,'Client',Observed), ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(queue) for _ in range(2)]
        assert all(f.result() == [1,2] for f in futures)
    assert len(children) == 4 and all(proc.poll() is not None for proc in children)
    assert len(samples) == 1
    return dict(shared=shared, rss=samples[0], after=rss(), reaped=4,
                seconds=round(monotonic()-start,3))


if __name__ == '__main__':
    scripts = Path(sys.argv[1])
    sys.path[:0] = [str(scripts/'wave'), str(scripts)]
    with TemporaryDirectory() as home, patch.dict(os.environ, HOME=home):
        print(json.dumps([exercise(sys.argv[2], shared) for shared in (False,True,True,False)]))
