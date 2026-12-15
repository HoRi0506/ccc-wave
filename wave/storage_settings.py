"""User-level thresholds for explicit previews. No retention or deletion side effects."""
import json
import os
from pathlib import Path

from completion import persist
from plan import require
from research import unique_keys
from run_snapshot import private_dir, read
from storage_policy import valid

PATH = Path.home() / 'Library/Application Support/CCC/storage-preview.json'


def settings():
    if not os.path.lexists(PATH):
        return dict(days=30, limit_mib=512)
    private_dir(PATH.parent)
    data = json.loads(read(PATH, 4096), object_pairs_hook=unique_keys)
    require(valid(data), 'invalid storage policy')
    return data


def configure(args):
    current = settings()
    if args:
        require(len(args) == 3 and args[0] == 'set', 'expected storage set DAYS LIMIT_MIB')
        require(all(s.isascii() and s.isdecimal() and len(s) <= 7 for s in args[1:]),
                'expected numeric thresholds')
        updated = dict(days=int(args[1]), limit_mib=int(args[2]))
        require(valid(updated), 'thresholds out of range')
        private_dir(PATH.parent)
        persist(PATH, updated)
        current = settings()
        require(current == updated, 'settings changed during save')
    return dict(state='configured' if args else 'current', policy=current,
                source='file' if PATH.exists() else 'defaults', automatic_deletion=False)


def main(args):
    try:
        print(json.dumps(configure(args)))
        return 0
    except (OSError, ValueError, RecursionError):
        print(json.dumps(dict(state='anchor', reason='check private settings and integer ranges')))
        return 1
