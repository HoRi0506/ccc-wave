"""Observe a trusted finish process. Only replay completion from a durable pass."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

from child_watch import remaining
from plan import load, require
from runner_lock import busy


def status(folder):
    path = folder/'combined.json'
    if not os.path.lexists(path):
        return None
    receipt = load(path)
    if receipt is None:
        return 'unknown'
    if isinstance(receipt, dict) and receipt.get('phase') == 'checking':
        if busy(folder) or remaining(folder):
            return 'checking'
        return 'interrupted'
    if isinstance(receipt, dict) and receipt.get('phase') == 'failed':
        return 'failed'
    if isinstance(receipt, dict) and set(receipt) == {'scope'}:
        return 'finished' if (folder/'finished.json').is_file() else 'checked'
    return 'unknown'


def recover(folder, head=None, pin=None):
    from combined_checks import scope
    from flow import finish
    # This path never runs integration, a test command or a provider.
    phase = status(folder)
    if phase not in ('checked', 'finished'):
        return dict(state='anchor', combined=phase, model_calls=0,
                    reason='no confirmed combined check; inspect before retry')
    require(not busy(folder) and not remaining(folder), 'execution still active')
    if head is None and pin is None:
        head = load(folder/'approved.json')
        pin = load(folder/'combined.json')['scope']
    require(load(folder/'combined.json') == dict(scope=pin), 'combined approval changed')
    _, _, _, current, key = scope(folder, head)
    require(pin == current, 'combined inputs changed')
    result = finish(folder, head, key, 'clear', expected_scope=pin)
    return dict(result, recovered=True, model_calls=0)


def supervise(args):
    import ccc_preview
    from controller import private
    require(len(args) == 3, 'expected RUN HEAD SHA')
    folder = Path(args[0])
    private(folder)
    command = [sys.executable, '-EsB', str(Path(ccc_preview.__file__).resolve()),
               'wave', 'finish-additions-trusted', *args]
    # Buffer the single response: a killed writer may have emitted partial JSON.
    child = subprocess.run(command, stdout=subprocess.PIPE)
    if child.returncode != -signal.SIGKILL:
        sys.stdout.buffer.write(child.stdout)
        return child.returncode if child.returncode >= 0 else 128-child.returncode
    ccc_preview.connect_viewer()
    result = recover(folder, *args[1:])
    print(json.dumps(result))
    return 0 if result['state'] == 'verified' else 1
