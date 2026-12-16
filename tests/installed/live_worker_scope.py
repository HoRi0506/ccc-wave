"""Opt-in paired test. Only other work in the plan changes between calls."""
import sys
from pathlib import Path
from live_worker_compare import correct, run_samples


def main(scripts, provider):
    sys.path[:0] = [str(scripts/'wave'), str(scripts), str(Path(__file__).resolve().parents[1])]
    from flow import PROPOSE
    from prompt_bytes import prompt_bytes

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
        return prompt_bytes(PROPOSE+' Output one raw JSON object only. No tools or commentary.',
                            dict(assignment=assignment, sources=sources, task=task),
                            worker_provider=provider if label=='B' else None)

    run_samples(provider, 'BAAB' if provider == 'codex' else 'ABBA', packet, correct)


if __name__ == '__main__':
    if len(sys.argv)!=4 or sys.argv[2]!='--live' or sys.argv[3] not in ('claude','codex'):
        raise SystemExit('SCRIPTS --live claude|codex')
    main(Path(sys.argv[1]).resolve(strict=True), sys.argv[3])
