"""Explicit live worker comparison. Four subscription calls per selected provider."""
import argparse
import ast
import json
from pathlib import Path
import runpy
import sys
import tempfile


def build_prompt(encoder):
    from flow import PROPOSE
    table = ''.join(f'LIMIT_{i} = {i * 7919 % 100003}\n' for i in range(420))
    sources = {'left.py': table, 'right.py': table, 'limit.py': 'def limit():\n    return 0\n'}
    task = dict(files=['limit.py'], context=['left.py', 'right.py'],
                question='Fix limit.py to return the sum of LIMIT_312 from left.py and '
                         'LIMIT_377 from right.py. Replace 0 with the two integer literals '
                         'in that order joined by +. No other changes.')
    return encoder(PROPOSE + ' Output one raw JSON object only. No tools or commentary.',
                   dict(assignment=dict(role_id='worker', sha256='a'*64),
                        sources=sources, task=task))


def correct(reply):
    if not isinstance(reply, dict) or set(reply) != {'files'}:
        return False
    files = reply['files']
    if not isinstance(files, dict) or set(files) != {'limit.py'}:
        return False
    expected = f'def limit():\n    return {312*7919%100003} + {377*7919%100003}'
    try:
        return ast.dump(ast.parse(files['limit.py'])) == ast.dump(ast.parse(expected))
    except (SyntaxError, ValueError, TypeError):
        return False


def compare(provider, baseline):
    from prompt_bytes import prompt_bytes

    prompts = dict(A=build_prompt(runpy.run_path(str(baseline))['prompt_bytes']),
                   B=build_prompt(prompt_bytes))
    if len(prompts['B']) >= len(prompts['A']):
        raise ValueError('expected shorter optimized input')
    run_samples(provider, 'ABBA', lambda label, index: prompts[label], correct)


def run_samples(provider, order, packet, validate, *, review=False):
    from peers import images
    from cgo_peer import invoke
    from child_watch import tracking, outstanding
    from cgo_usage import record
    from transport import WORKER, REVIEWER
    from agent_cost import estimate
    from acceptance.comparison_totals import totals

    stage = 'review' if review else 'work'
    role = dict(role=stage, task_id='compare', provider=provider,
                model=WORKER if provider == 'codex' else REVIEWER,
                effort='high' if provider == 'codex' else 'medium')
    if review:
        role['effort'] = 'xhigh' if provider == 'codex' else 'high'
    bundle = dict(images=images())
    rows = {'A': [], 'B': []}
    sessions = set()
    for i, label in enumerate(order, 1):
        payload = packet(label, len(rows[label]))
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            path = root/'usage'
            with tracking(root, i), record(path, stage, None, role):
                sid, reply = invoke(bundle, role, payload, lambda: False)
            if outstanding(root) or sid in sessions:
                raise ValueError('provider not reaped or reused session')
            sessions.add(sid)
            usage = json.loads(path.read_bytes())['usage']
            units = estimate(role, usage)
            rows[label].append((usage['input'], usage['cached'], usage['output'], units))
            print(json.dumps(dict(case=label, valid=validate(reply), units=units, usage=usage,
                                  size=len(payload))), flush=True)
    print(json.dumps({key: totals(samples) for key, samples in rows.items()}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scripts', type=Path)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('--live', choices=['codex','claude'], required=True)
    args = parser.parse_args()
    scripts = args.scripts.resolve(strict=True)
    sys.path[:0] = [str(scripts/'wave'), str(scripts), str(Path(__file__).resolve().parents[1])]
    compare(args.live, args.baseline)
