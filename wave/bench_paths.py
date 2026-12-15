"""Package path checks."""
import keyword
import re

_IDENT = re.compile(r'[A-Za-z][A-Za-z0-9_]*')


def _ok(part):
    return _IDENT.fullmatch(part) is not None and not keyword.iskeyword(part)


def _split(name):
    if not isinstance(name, str):
        raise ValueError('name must be a string')
    parts = name.split('/')
    if not 1 <= len(parts) <= 9:
        raise ValueError('invalid depth')
    dirs, last = parts[:-1], parts[-1]
    if not last.endswith('.py'):
        raise ValueError('missing .py suffix')
    stem = last[:-3]
    for d in dirs:
        if not _ok(d):
            raise ValueError('invalid directory: %r' % d)
    if not (_ok(stem) or (stem == '__init__' and dirs)):
        raise ValueError('invalid file name: %r' % last)
    return dirs, stem


def module(name):
    dirs, stem = _split(name)
    return '.'.join(dirs + [stem])


def validate_layout(paths):
    if not isinstance(paths, list) or not paths:
        raise ValueError('paths must be a nonempty list')
    seen = set()
    names = {}
    for p in list(paths):
        dirs, stem = _split(p)
        if p in seen:
            raise ValueError('duplicate path: %r' % p)
        seen.add(p)
        entries = [(tuple(dirs[:i]), d, 'd') for i, d in enumerate(dirs)]
        entries.append((tuple(dirs), stem, 'f'))
        for parent, comp, kind in entries:
            key = (parent, comp.lower())
            prev = names.get(key)
            if prev is None:
                names[key] = (comp, kind)
            elif prev != (comp, kind) or kind == 'f':
                raise ValueError('conflicting path component: %r' % p)
    return None
