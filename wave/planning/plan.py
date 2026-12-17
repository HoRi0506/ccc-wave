"""Bind portable tasks to a small declared source set. No repository reads for research."""
import hashlib
import json
import os
from pathlib import Path
from research import require, text, validate_url, day, unique_keys, LEVELS
from checks import GROUPS, excluded


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()


def digest(obj):
    return hashlib.sha256(encode(obj)).hexdigest()


def load(path):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 1048576,
            'expected a small regular file')
    return json.loads(path.read_bytes(), object_pairs_hook=unique_keys)


def save(path, obj):
    with path.open('xb') as stream:
        stream.write(encode(obj) + b'\n')


def source(root, name):
    path = Path(text(name, 500))
    require(not path.is_absolute() and str(path) == name and '..' not in path.parts
            and path.suffix.lower() in set.union(*GROUPS.values()), 'source path')
    entry = root
    for part in path.parts:
        entry /= part
        require(not excluded(entry), 'private or linked source')
    require(entry.is_file() and entry.stat().st_size <= 65536 and entry.stat().st_nlink == 1,
            'expected small unlinked source')
    return entry.read_bytes().decode()


def _task_creates(task):
    if 'create' not in task:
        return ()
    names = task['create']
    require(isinstance(names, list) and names
            and all(isinstance(name, str) for name in names), 'create files')
    require(len(set(names)) == len(names)
            and all(name in task['files'] for name in names), 'create files')
    return names


def _create_source(root, name):
    path = Path(text(name, 500))
    require(not path.is_absolute() and str(path) == name and path.parts
            and '..' not in path.parts and '\x00' not in name
            and path.suffix.lower() in set.union(*GROUPS.values()), 'source path')
    entry = root
    try:
        for index, part in enumerate(path.parts):
            parent = entry
            entry /= part
            require(not excluded(entry) and not entry.is_symlink(),
                    'private or linked source')
            if parent.exists():
                require(parent.is_dir(), 'invalid create parent')
                require(not any(child != part and child.casefold() == part.casefold()
                                for child in os.listdir(parent)),
                        'casefold source collision')
            if index == len(path.parts) - 1:
                require(not entry.exists(), 'create target exists')
            else:
                require(not entry.exists() or entry.is_dir(), 'invalid create parent')
    except OSError:
        raise ValueError('invalid create path') from None


def _create_conflicts(names):
    declared, prefixes = set(), {}
    for name in names:
        parts = Path(name).parts
        folded = tuple(part.casefold() for part in parts)
        require(folded not in declared, 'overlapping writes')
        declared.add(folded)
        for depth in range(1, len(parts) + 1):
            require(prefixes.setdefault(folded[:depth], parts[:depth]) == parts[:depth],
                    'casefold source collision')
    for parts in declared:
        require(not any(parts[:depth] in declared for depth in range(1, len(parts))),
                'file/ancestor conflict')


def selection(provider, review=False):
    require(provider in ('codex', 'claude'), 'provider')
    from codex_catalog import selected
    if provider == 'codex':
        model = selected()
        effort = 'xhigh' if review else 'high'
    else:
        model = 'claude-opus-5-5'
        effort = 'high' if review else 'medium'
    if type(provider) is str and type(review) is bool:
        try:
            from native_metrics import call
        except ImportError:
            call = None
        native = None
        if call is not None:
            try:
                native = call('ccc_effort', 1 if provider == 'codex' else 2,
                              1 if review else 0)
            except Exception:
                native = None
        if type(native) is int and native in (1, 2, 3):
            effort = ('medium', 'high', 'xhigh')[native - 1]
    return dict(provider=provider, model=model, effort=effort)


def prepare(plan, *, assigned=False):
    mode = plan['mode']
    research = mode == 'research'
    fields = set(plan)
    bench_mode = 'workbench' in fields
    if bench_mode:
        require(mode=='code' and plan['workbench'] is True and plan.get('repair') is True,
                'workbench requires repairable code')
        fields.remove('workbench')
        from bench_scope import collect
    if 'repair' in fields:
        require((mode == 'code' and type(plan['repair']) is bool)
                or (research and plan.get('level') == 'full' and plan['repair'] is True),
                'repair flag')
        fields.remove('repair')
    require(mode in ('research','code') and fields - {'locale'} == {'mode','level','tasks',
            'sources' if research else 'root'}, 'plan fields')
    require(plan['level'] in (LEVELS if research else ('full',)), 'verification level')
    if 'locale' in fields:
        require(plan['locale'] in ('ko','en','ja','zh','fr','de','es','pt','ru','it'), 'locale')
    limit = 8 if assigned and not research and not bench_mode else 2
    require(isinstance(plan['tasks'], list) and 1 <= len(plan['tasks']) <= limit, 'task count')
    if research:
        sources = plan['sources']
        require(isinstance(sources, list) and len(sources) <= 16, 'provide source excerpts')
        for s in sources:
            require(set(s) == {'url','published','checked','locator','excerpt'}, 'source fields')
            validate_url(s['url'])
            text(s['locator'])
            text(s['excerpt'], 6000)
            day(s['checked'])
            if s['published'] is not None:
                require(day(s['published']) <= day(s['checked']), 'source date')
    else:
        root = Path(plan['root'])
        require(root.is_absolute() and root.resolve() == root and root.is_dir()
                and root not in (Path('/'), Path.home()), 'project root')
    roles, originals, owners, creates = [], {}, set(), []
    for task in plan['tasks']:
        fields = set(task)
        if bench_mode:
            fields.discard('context')
        if not research and not bench_mode:
            fields.discard('create')
        if research and not sources:
            from public_search import validate_search
            validate_search(task.get('search'))
            fields.remove('search')
        require(fields == ({'question','provider'} if research else
                              {'question','provider','files'} | ({'tests'} if bench_mode else set())), 'task fields')
        text(task['question'])
        provider = task['provider']
        roles.append([selection(provider), selection('codex' if provider == 'claude' else 'claude', True)])
        if not research:
            require(isinstance(task['files'], list) and 1 <= len(task['files']) <= 8, 'files')
            if bench_mode:
                continue
            task_creates = _task_creates(task)
            creates.extend(task_creates)
            for name in task['files']:
                if name in task_creates:
                    _create_source(root, name)
                    originals[name] = ''
                    continue
                body = source(root, name)
                inode = (root / name).stat().st_ino
                require(inode not in owners, 'overlapping writes')
                owners.add(inode)
                originals[name] = body
    if bench_mode:
        originals = collect(root,plan['tasks'])
    if creates:
        _create_conflicts(name for task in plan['tasks'] for name in task['files'])
    require(len(encode([plan, originals])) < 128000, 'narrow the request')
    return roles, originals
