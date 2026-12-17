"""Opt-in paired test. Only other work in the plan changes between calls."""
import sys
from pathlib import Path
from live_worker_compare import correct, run_samples


def main(scripts, provider, *, balanced=False, baseline=None):
    sys.path[:0] = [str(scripts/'wave'), str(scripts), str(Path(__file__).resolve().parents[1])]
    from flow import PROPOSE
    from prompt_bytes import prompt_bytes

    import runpy
    original = runpy.run_path(str(baseline))['prompt_bytes'] if baseline else None

    def packet(label, i):
        table = ''.join(f'LIMIT_{n} = {n * 7919 % 100003}\n' for n in range(900))
        sources = {'left.py': table, 'right.py': table+'# end\n',
                   'limit.py': 'def limit():\n    return 0\n'}
        task = dict(files=['limit.py'], context=['left.py', 'right.py'],
                    question='Fix limit.py to return the sum of LIMIT_312 from left.py and '
                             'LIMIT_377 from right.py. Replace 0 with the two integer literals '
                             'in that order joined by +. No other changes.')
        assignment = dict(role_id='worker', sha256=str(i)*64,
                          context=dict(id='limit', scope_key=str(i+2)*64, done='return sum'))
        encoder = original if label == 'A' and original else prompt_bytes
        return encoder(PROPOSE+' Output one raw JSON object only. No tools or commentary.',
                            dict(assignment=assignment, sources=sources, task=task),
                            worker_provider=provider if label=='B' or original else None)

    order = 'BAAB' if provider == 'codex' else 'ABBA'
    if balanced:
        order += 'ABBA' if provider == 'codex' else 'BAAB'
    run_samples(provider, order, packet, correct)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scripts', type=Path)
    parser.add_argument('--live', choices=('claude', 'codex'), required=True)
    parser.add_argument('--balanced', action='store_true', help='eight calls, both orders')
    parser.add_argument('--baseline', type=Path, help='trusted previous prompt_bytes.py')
    args = parser.parse_args()
    main(args.scripts.resolve(strict=True), args.live, balanced=args.balanced, baseline=args.baseline)
