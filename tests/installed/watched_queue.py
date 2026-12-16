"""Drive the installed watch command with real process loss before admission."""
import json
import os
from pathlib import Path
import subprocess
import sys


def watched(root, args, url, pool):
    # Only the isolated installation is instrumented. Kill exactly the process
    # that reaches the waiting boundary, never the test runner or a provider.
    scripts = root/'scripts'
    entry = scripts/'ccc_preview.py'
    original = entry.read_text()
    hooks = """
import sys, os, signal
from pathlib import Path
from uuid import uuid4
sys.path[:0] = [str(Path(__file__).parent/'wave'), str(Path(__file__).parent)]
import flow, queue_supervisor, dashboard, cgo_peer
flow.images = lambda: []
dashboard.shared_viewer = lambda **kw: (os.environ['FIXTURE_URL'], os.environ['CCC_LIVE_SOCKET'])
def invoke(bundle, role, prompt, stop):
    if role['role']=='work':
        return uuid4().hex, dict(files={'fourth.py':'x=2\\n'})
    return uuid4().hex, dict(verdict='pass', findings=[])
cgo_peer.invoke = invoke
if os.environ.get('CCC_QUEUE_WATCH'):
    queue_supervisor.await_slot = lambda *_: os.kill(os.getpid(), signal.SIGKILL)
"""
    entry.write_text(hooks + '\n' + original)
    cmd = [sys.executable, '-EsB', str(entry), 'wave', 'watch-assigned', *args]
    process = subprocess.Popen(cmd, env=dict(os.environ, FIXTURE_URL=url),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        lines = []
        for line in process.stderr:
            lines.append(line)
            if line.startswith('queue waiter '):
                break
        assert any(line.startswith('queue owner restored') for line in lines), lines
        assert lines[-1].startswith('queue waiter '), lines
    finally:
        entry.write_text(original)

    def collect():
        out, err = process.communicate()
        assert process.returncode == 0, (out, err)
        return json.loads(out)

    return pool.submit(collect)
