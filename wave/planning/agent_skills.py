"""Only packaged agent skills are eligible. Read instructions on selection."""
from pathlib import Path
import re

from plan import digest, require, text
from skill_match import match
from skill_metadata import parse
from skill_signals import signals

ROOT = Path(__file__).with_name('skills')


def read_card(key, *, body=False):
    require(isinstance(key, str) and re.fullmatch('[a-z][a-z0-9-]{0,47}', key),
            'invalid skill id')
    path = ROOT/key/'SKILL.md'
    require(not ROOT.is_symlink() and not path.parent.is_symlink() and not path.is_symlink()
            and path.is_file() and path.stat().st_size <= 8192, 'invalid skill file')
    with path.open(encoding='utf-8') as stream:
        require(stream.readline() == '---\n', 'missing skill header')
        lines = [stream.readline() for _ in range(3)]
        require(stream.readline() == '---\n', 'invalid skill header')
        metadata = parse(''.join(lines).rstrip('\n'), key)
        if not body:
            return metadata
        return text(' '.join(stream.read().split()), 900)


def catalog():
    require(ROOT.is_dir() and not ROOT.is_symlink(), 'missing skill directory')
    cards = {item.name:read_card(item.name) for item in sorted(ROOT.iterdir())
             if not item.name.startswith('.')}
    # Preserve the primary role, then prioritize evidence and navigation.
    order = ('implement', 'repair', 'tests', 'evidence', 'navigation',
             'mapping', 'context', 'multi', 'specialist')
    return dict(sorted(cards.items(), key=lambda kv: min(order.index(t) for t in kv[1][1])))


def bind(task, node, executable):
    if 'skills' not in task:
        return
    cards_by_id = catalog()
    keys = task['skills']
    if keys == 'auto':
        hints = signals(task['kind'], task['files'], task.get('context', []))
        automatic = {k:v[1] for k,v in cards_by_id.items()
                     if 'specialist' not in v[1]}
        keys = match(automatic, hints)[:3]
    require(isinstance(keys, list) and len(keys) <= 3
            and all(isinstance(k, str) and k in cards_by_id for k in keys)
            and len(keys) == len(set(keys)), 'invalid internal skills')
    cards = {k:read_card(k, body=True) for k in keys}
    node['skills'] = list(cards)
    node['skill_digest'] = digest(cards)
    if cards:
        question = text(executable['question'])
        guidance = ' '.join(f'[{k}] {v}' for k,v in cards.items())
        executable['question'] = text(question+' Internal guidance within existing scope: '+guidance)
