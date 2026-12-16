"""Four explicit subscription requests per provider on a synthetic mixed-source task."""
import argparse
from pathlib import Path
import sys
from unittest.mock import patch

from live_worker_compare import correct, run_samples


def packet(root):
    import agent_skills
    from flow import PROPOSE
    from prompt_bytes import prompt_bytes
    sources = {'left.rs': f'pub const LEFT: i32 = {312*7919%100003};',
               'right.h': f'#define RIGHT {377*7919%100003}',
               'limit.py': 'def limit():\n    return 0\n'}
    task = dict(files=['limit.py'], context=['left.rs', 'right.h'],
                question='Fix limit.py to return LEFT from left.rs plus RIGHT from right.h. '
                         'Replace 0 with those two integer literals in that order joined by +. '
                         'No other changes.')
    node = {}
    with patch.object(agent_skills, 'ROOT', root/'wave/skills'):
        agent_skills.bind(dict(task, kind='implement', skills='auto'), node, task)
    assert node['skills'] == ['implementation', 'lsp-navigation', 'repo-map']
    return prompt_bytes(PROPOSE + ' Output one raw JSON object only. No tools or commentary.',
                        dict(assignment=dict(role_id='worker', sha256='a'*64),
                             sources=sources, task=task))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scripts', type=Path)
    parser.add_argument('previous', type=Path)
    parser.add_argument('--live', choices=['codex','claude'], required=True)
    args = parser.parse_args()
    sys.path[:0] = [str(args.scripts/'wave'), str(args.scripts), str(Path(__file__).resolve().parents[1])]
    prompts = dict(A=packet(args.previous), B=packet(args.scripts))
    assert len(prompts['B']) < len(prompts['A'])
    run_samples(args.live, 'ABBA', lambda label, index: prompts[label], correct)
