"""Opt-in synthetic CCC CLI probe. Three paid calls per selected provider."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace


def payload(suffix):
    # A fixed synthetic table shared across both providers and all three calls.
    rows = [[i, (i * 7919) % 100003] for i in range(640)]
    body = dict(contract='Read the row whose first field equals lookup. Return only '
                'a JSON object with the key value and the second field as integer. '
                'No tools or commentary.', rows=rows, lookup=suffix)
    return json.dumps(body, separators=(',', ':')).encode(), rows[suffix][1]


def probe(provider):
    from peers import images
    from cgo_peer import invoke
    from cgo_usage import record
    from child_watch import tracking, outstanding
    from run_resources import observing
    from transport import WORKER, REVIEWER

    role = dict(role='work', provider=provider, task_id='cache-probe',
                model=WORKER if provider == 'codex' else REVIEWER,
                effort='high' if provider == 'codex' else 'medium')
    bundle = dict(images=images())
    from acceptance.repeat_metrics import summarize
    samples = []
    sessions = set()
    for ordinal, (label, suffix) in enumerate((('first', 521), ('repeat', 521),
                                               ('suffix', 523)), 1):
        prompt, expected = payload(suffix)
        monitor = SimpleNamespace(lock=threading.Lock(),
                                  live=SimpleNamespace(data={'pulse': {}}))
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            path = folder/'usage'
            with observing(monitor), tracking(folder, ordinal), record(path, 'work', None, role):
                session, reply = invoke(bundle, role, prompt, lambda: False)
            if session in sessions or reply != {'value': expected}:
                raise ValueError('unexpected session or answer')
            sessions.add(session)
            if not (folder/f'.call-{ordinal}-started').exists():
                raise ValueError('missing process evidence')
            data = json.loads(path.read_bytes())
            sample = monitor.live.data['pulse'].get('rss_sample', [None, 0])
            remaining = outstanding(folder)
            print(json.dumps(dict(provider=provider, case=label, usage=data['usage'],
                                  elapsed_ms=data['elapsed_ns']//1000000,
                                  rss_bytes=sample[0], samples=sample[1],
                                  remaining=remaining)), flush=True)
            usage = data['usage']
            if type(usage['input']) is not int or type(usage['cached']) is not int:
                raise ValueError('missing usage counters')
            samples.append((usage['input'], usage['cached'], sample[0], int(remaining)))
            if remaining:
                raise RuntimeError('outstanding provider group or lease')
    print(json.dumps(dict(provider=provider, summary=summarize(samples))))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scripts', type=Path)
    parser.add_argument('--live', choices=['codex', 'claude'], required=True)
    args = parser.parse_args()
    os.umask(0o077)
    root = args.scripts.resolve(strict=True)
    sys.path[:0] = [str(root/'wave'), str(root), str(Path(__file__).resolve().parents[1])]
    probe(args.live)
