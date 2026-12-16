"""Cross-process observations and a full, offline replan after executor loss."""
import json
from pathlib import Path
import subprocess
import time
from unittest.mock import patch
from uuid import uuid4


def observe_again(binary, folder, expected):
    # A new CLI process has no access to the original Python observer's memory.
    output = subprocess.check_output([binary, 'wave', 'status', str(folder)])
    assert json.loads(output) == expected
    import run_events
    now = time.time()
    for hours in (24, -24):
        with patch.object(time, 'time', return_value=now + hours * 3600):
            assert run_events.snapshot(folder) == expected


def complete_revision(revised, project):
    import cgo_peer
    import flow
    from plan import load
    calls = []

    def provider(bundle, role, prompt, stop):
        stage = role['role']
        calls.append(stage)
        if stage == 'work':
            return uuid4().hex, dict(files={'stub.py': 'value = 1\n'})
        return uuid4().hex, dict(verdict='pass', findings=[])

    folder = Path(revised['run'])
    head = revised['head']
    with patch.object(flow, 'images', return_value=[]), patch.object(cgo_peer, 'invoke', provider):
        candidate = flow.go(folder, head)
        args = folder, head, candidate['result_hash']
        assert flow.integrate(*args)['state'] == 'verified_integration'
        assert flow.finish(*args, 'clear')['state'] == 'verified'
        assert flow.finish(*args, 'clear')['replayed']
        assert calls == ['confirm', 'work', 'review', 'final'], calls
        assert load(folder/'frame.json')['pulse']['audit'] == 'pass'
        assert (project/'stub.py').read_text() == 'value = 0\n'
