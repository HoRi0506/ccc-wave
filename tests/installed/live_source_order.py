"""Offline prefix comparison by default. --live sends four CCC usage fixtures, eight with --balanced."""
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


def prepare(*, use_map=False, balanced=False, provider=None):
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
    if use_map:
        from repo_map import command
        report = command([str(base), '2097152', TARGET, '--', *CONTEXT])
        selected = [name for name in CONTEXT if name in report['selected']]
        required = {'call_cost.py', 'cache_writes.py', 'usage_totals.py', 'agent_cost.py'}
        if report['uncertain'] or len(selected) == len(CONTEXT) or not required.issubset(selected):
            raise ValueError('need a certain, reduced fixture')
        print(json.dumps(dict(selected=selected, total=len(sources))))
    pairs = dict(A=[], B=[])
    for version in range(1, 5 if balanced else 3):
        sources[TARGET] = f'# revision {version}\n' + original
        a = prompt_bytes(PROPOSE+' No tools. Only JSON.', dict(task=task, sources=sources),
                         worker_provider=provider if use_map else None)
        if use_map:
            subset = {k:sources[k] for k in [TARGET, *selected]}
            b = prompt_bytes(PROPOSE+' No tools. Only JSON.',
                             dict(task=dict(task, context=selected), sources=subset),
                             worker_provider=provider)
        else:
            b = experimental_packet(a)
            for provider in ('codex', 'claude'):
                actual = prompt_bytes(PROPOSE+' No tools. Only JSON.',
                                      dict(task=task, sources=sources), worker_provider=provider)
                assert actual == b, provider
        if not use_map and (a == b or json.loads(a) != json.loads(b) or len(a) != len(b)):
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
    parser.add_argument('--repo-map', action='store_true')
    parser.add_argument('--live', choices=['codex', 'claude'])
    parser.add_argument('--balanced', action='store_true', help='eight calls instead of four')
    args = parser.parse_args()
    scripts = args.scripts.resolve(strict=True)
    sys.path[:0] = [str(scripts/'wave'), str(scripts), str(ROOT/'tests')]
    prompts, expected = prepare(use_map=args.repo_map, balanced=args.balanced, provider=args.live)
    print(json.dumps({k: len(os.path.commonprefix(v)) for k, v in prompts.items()}))
    if args.live:
        order = 'ABBA' if args.live == 'codex' else 'BAAB'
        if args.balanced:
            order += 'BAAB' if args.live == 'codex' else 'ABBA'
        run_samples(args.live, order, lambda label, i: prompts[label][i],
                    lambda reply: matches(reply, expected))
