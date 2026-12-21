"""Bind the exact staged project and ordered additions to a local review."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from plan import digest, require


def fingerprint(dest):
    records = []
    for path in sorted(dest.rglob('*')):
        require(not path.is_symlink(), 'unexpected staged link')
        content = sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        records.append((str(path.relative_to(dest)), path.stat().st_mode, content))
    return digest(records)


def inspect_tree(root, files):
    import checks
    import session_scope
    source = Path(root).resolve(strict=True)
    session_scope.allowed(source, session_scope.active())
    with TemporaryDirectory(prefix='ccc-scope-') as work:
        dest = Path(work).resolve()/'project'
        checks.stage(source, dest, list(files))
        return fingerprint(dest)


def validate_tree(dest, expected):
    require(fingerprint(dest) == expected, 'staged project changed; review again')
