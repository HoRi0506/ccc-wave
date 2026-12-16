"""Opt-in crossover test for repeated sources in peer review. Four calls per CLI."""
import argparse
import json
from pathlib import Path
import runpy
import sys

from live_worker_compare import run_samples


def packet(encode, defect):
    from review_instructions import instructions
    lines = ''.join(f'K{i} = {i*37}\n' for i in range(160))
    original = lines + 'def offset(x): return x\n'
    changed = lines + 'def offset(x): return x + 1\n'
    names = ['east.py','west.py']
    task = dict(files=names, question='Preserve all constants. east.py offset must add 1. '
                f'west.py offset must add {2 if defect else 1}. Review both files.')
    body = dict(task=task, originals=dict.fromkeys(names, original),
                candidate=dict(files=dict.fromkeys(names, changed)))
    rule = instructions('review', 1, body, True)
    return encode(rule+' Return only JSON with verdict pass or revise and findings '
                  '(empty list on pass, concrete strings on revise). No tools.', body)


def main(args):
    from prompt_bytes import prompt_bytes
    from functools import partial
    provider = 'codex' if args.candidate_only else 'claude'
    optimized = partial(prompt_bytes, review_provider=provider)
    old = runpy.run_path(str(args.previous/'wave/prompt_bytes.py'))['prompt_bytes']
    pairs = {key:[packet(fn, flag) for flag in (False,True)]
             for key,fn in [('A',old),('B',optimized)]}
    for a,b in zip(*pairs.values()):
        assert len(b) < len(a)
        if args.candidate_only:
            assert a.split(b'"candidate":',1)[0] == b.split(b'"candidate":',1)[0]
        data = json.loads(b)['input']
        for field,files in [('original_copy_of',data['originals']),
                            ('candidate_copy_of',data['candidate']['files'])]:
            for name,source in data.pop(field,{}).items():
                files[name] = files[source]
        assert data == json.loads(a)['input']
    if not args.live:
        print([len(x[0]) for x in pairs.values()])
        return
    expected = iter(['pass','pass','revise','revise'])

    def valid(reply):
        verdict = next(expected)
        return (reply.get('verdict') == verdict and isinstance(reply.get('findings'),list)
                and bool(reply['findings']) == (verdict == 'revise'))

    run_samples(args.live, args.order, lambda key,i:pairs[key][i], valid, review=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scripts', type=Path)
    parser.add_argument('previous', type=Path)
    parser.add_argument('--order', choices=['ABBA','BAAB'], default='ABBA')
    parser.add_argument('--candidate-only', action='store_true')
    parser.add_argument('--live', choices=['codex','claude'])
    args = parser.parse_args()
    sys.path[:0] = [str(args.scripts/'wave'), str(args.scripts), str(Path(__file__).resolve().parents[1])]
    main(args)
