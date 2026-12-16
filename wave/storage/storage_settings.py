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


def compact_enabled(policy):
    flag = PATH.with_name('storage-compact.json')
    if not os.path.lexists(flag):
        return False
    private_dir(flag.parent)
    saved = json.loads(read(flag, 4096), object_pairs_hook=unique_keys)
    return valid(saved) and saved == policy and policy['days'] >= 1


def configure(args):
    from auto_archive import enabled
    current = settings()
    auto = PATH.with_name('auto-archive.json')
    flag = PATH.with_name('storage-compact.json')
    if args and args[0] == 'auto':
        require(args in (['auto','on'], ['auto','off']), 'expected auto on or off')
        private_dir(PATH.parent)
        if args[1] == 'on':
            require(current['days'] >= 1, 'minimum age is one day')
            persist(auto, current)
        else:
            auto.unlink(missing_ok=True)
    elif args and args[0] == 'compact':
        require(args in (['compact', 'on'], ['compact', 'off']), 'expected compact on or off')
        private_dir(PATH.parent)
        if args[1] == 'on':
            require(current['days'] >= 1, 'minimum age is one day')
            persist(flag, current)
        else:
            flag.unlink(missing_ok=True)
    elif args:
        require(len(args) == 3 and args[0] == 'set', 'expected storage set DAYS LIMIT_MIB')
        require(all(s.isascii() and s.isdecimal() and len(s) <= 7 for s in args[1:]),
                'expected numeric thresholds')
        updated = dict(days=int(args[1]), limit_mib=int(args[2]))
        require(valid(updated), 'thresholds out of range')
        private_dir(PATH.parent)
        if current != updated:
            auto.unlink(missing_ok=True)
            flag.unlink(missing_ok=True)
        persist(PATH, updated)
        current = settings()
        require(current == updated, 'settings changed during save')
    return dict(state='configured' if args else 'current', policy=current,
                source='file' if PATH.exists() else 'defaults', automatic_deletion=False,
                compact_selected=compact_enabled(current), automatic_archive=enabled(current))


def main(args):
    try:
        print(json.dumps(configure(args)))
        return 0
    except (OSError, ValueError, RecursionError):
        print(json.dumps(dict(state='anchor', reason='check private settings and integer ranges')))
        return 1
