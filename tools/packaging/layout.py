"""Source domains share the flat module namespace of installed CCC scripts."""


def modules(root):
    names = set()
    for path in sorted(root.rglob('*.py')):
        if path.name.startswith('._'):
            continue
        if path.is_symlink() or path.name in names:
            raise ValueError('duplicate or linked Wave module: ' + path.name)
        names.add(path.name)
        yield path
