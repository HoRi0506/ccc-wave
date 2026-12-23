"""Same real Pyright requests under simulated normal and warning pressure."""
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Barrier, Event
from time import monotonic
from unittest.mock import patch


def rss():
    from rss_tree import tree_rss
    with subprocess.Popen(['/bin/ps', '-axo', 'pid=,ppid=,rss='], stdout=subprocess.PIPE) as child:
        data, _ = child.communicate()
        assert child.returncode == 0
        rows = [tuple(map(int, line.split())) for line in data.splitlines() if line.strip()]
        return tree_rss([row for row in rows if row[0] != child.pid], os.getpid())


def load_run_ready():
    """Return the installed queue entry point; only an absent module selects an older route."""
    try:
        import queue_callbacks
    except ModuleNotFoundError as error:
        if error.name != 'queue_callbacks':
            raise
    else:
        # Older installs ship queue_callbacks without run_ready.
        if hasattr(queue_callbacks, 'run_ready'):
            return queue_callbacks.run_ready
    try:
        from queue_host import run_ready
    except ModuleNotFoundError as error:
        if error.name != 'queue_host':
            raise
        from ready_queue import run_ready
    return run_ready


def exercise(project, server, pressure):
    import language
    import lsp_client
    from memory_pressure import live_capacity
    run_ready = load_run_ready()
    snapshots, children = [], []
    barrier = Barrier(1 if pressure == 2 else 2, action=lambda: snapshots.append(rss()))

    class Observed(lsp_client.Client):
        def __init__(self, proc):
            children.append(proc)
            super().__init__(proc)

        def call(self, method, params):
            if method == 'shutdown':
                barrier.wait(timeout=30)
            return super().call(method, params)

    def worker(lane, parents):
        row = language.query(project, 'provider_cache.py', 'definition', 5, 29,
                             env=dict(os.environ), server=server)
        assert row['engine'] == 'lsp' and 'call_cost.py' in json.dumps(row['result'])
        return lane

    start = monotonic()
    before = rss()
    with patch.object(lsp_client, 'Client', Observed), patch('memory_pressure.mac_level', return_value=pressure):
        assert run_ready({1: (), 2: ()}, {}, worker, Event(), capacity=live_capacity) == [1, 2]
    assert len(children) == 2 and all(p.poll() is not None for p in children)
    assert len(snapshots) == (2 if pressure == 2 else 1)
    return dict(level=pressure, before=before, observed=max(snapshots), after=rss(),
                elapsed=round(monotonic()-start,3), reaped=len(children))


if __name__ == '__main__':
    assert sys.platform == 'darwin'
    scripts = Path(sys.argv[1])
    sys.path[:0] = [str(scripts/'wave'), str(scripts)]
    project = Path(__file__).resolve().parents[2]/'wave/usage'
    from memory_pressure import mac_level
    print(json.dumps(dict(actual=mac_level(), rows=[exercise(project, sys.argv[2], level)
                                                  for level in (1,2,2,1)])))
