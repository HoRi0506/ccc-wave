"""Offline prefix comparison by default. --live sends four CCC usage fixtures."""
import argparse
import ast
import json
import os
from pathlib import Path
import sys

from live_worker_compare import run_samples
from stable_sources import experimental_packet

ROOT = Path(__file__).resolve().parents[2]
TARGET = 'provider_cache.py'
CONTEXT = ['agent_cost.py', 'cache_diagnosis.py', 'cache_report.py', 'cache_writes.py',
           'call_cost.py', 'final_focus.py', 'repeat_questions.py', 'shared_question.py',
           'source_refs.py', 'usage_totals.py', 'worker_refs.py']


def prepare():
    from flow import PROPOSE
    from prompt_bytes import prompt_bytes

    base = ROOT / 'wave/usage'
    sources = {key: (base/key).read_text() for key in [TARGET, *CONTEXT]}
    original = sources[TARGET]
    expected = original.replace("0 if provider == 'codex' else 1", "('codex','claude').index(provider)")
    if expected == original or len(set(sources.values())) != len(sources):
        raise ValueError('update source fixture')
    task = dict(files=[TARGET], context=CONTEXT, question=(
        "Refactor only provider_cache.py. Replace the assignment to index with index = "
        "('codex', 'claude').index(provider). Keep all other code unchanged."))
    pairs = dict(A=[], B=[])
    for version in (1, 2):
        sources[TARGET] = f'# revision {version}\n' + original
        a = prompt_bytes(PROPOSE+' No tools. Only JSON.', dict(task=task, sources=sources))
        b = experimental_packet(a)
        if a == b or json.loads(a) != json.loads(b) or len(a) != len(b):
            raise ValueError('expected key order change only')
        pairs['A'].append(a)
        pairs['B'].append(b)
    return pairs, ast.dump(ast.parse(expected))


def matches(reply, expected):
    try:
        return (set(reply) == {'files'} and set(reply['files']) == {TARGET}
                and ast.dump(ast.parse(reply['files'][TARGET])) == expected)
    except (SyntaxError, ValueError, TypeError, KeyError):
        return False


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scripts', type=Path)
    parser.add_argument('--live', choices=['codex', 'claude'])
    args = parser.parse_args()
    scripts = args.scripts.resolve(strict=True)
    sys.path[:0] = [str(scripts/'wave'), str(scripts), str(ROOT/'tests')]
    prompts, expected = prepare()
    print(json.dumps({k: len(os.path.commonprefix(v)) for k, v in prompts.items()}))
    if args.live:
        order = 'ABBA' if args.live == 'codex' else 'BAAB'
        run_samples(args.live, order, lambda label, i: prompts[label][i],
                    lambda reply: matches(reply, expected))
