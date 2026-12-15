"""CCC public dashboard target contract."""

from pathlib import PurePosixPath

FOLDERS = ['', 'src', 'tests', 'app', 'lib', 'api', 'web', 'server',
           'client', 'dashboard', 'wave', 'scripts', 'tools']
NAMES = ['', 'main.py', 'app.py', 'main.rs', 'lib.rs', 'mod.rs', 'main.cpp',
         'main.c', 'Main.java', 'index.js', 'app.js', 'style.css',
         'index.html', 'main.go', 'index.ts']
# Extended basename codes 40–61 are sent only to viewers that advertise them.
# Append only. Keep stable for restored dashboard history.
EXTRA_NAMES = [
    'sol_cost.py', 'opus_cost.py', 'test_cost.py', 'call_cost.py', 'pulse.py',
    'test_call_cost.py', 'target_scope.py', 'test_target_scope.py', 'peers.py',
    'plan.py', 'flow.py', 'usage.py', 'test_usage.py', 'server.py', 'client.py',
    'models.py', 'routes.py', 'utils.py', '__init__.py', 'conftest.py',
    'usage_totals.py', 'test_usage_totals.py',
]
EXTENSIONS = ['.py', '.rs', '.cpp', '.c', '.java', '.js', '.css', '.html',
              '.go', '.ts', '.tsx', '.hpp', '.h']


def _folder(paths):
    parents = {p.parent.name for p in paths}
    if len(parents) == 1:
        parent = parents.pop()
        if parent in FOLDERS:
            return FOLDERS.index(parent)
    return 0


def _kind(paths, names):
    if len(paths) == 1 and paths[0].name in NAMES:
        return NAMES.index(paths[0].name)
    if names and len(paths) == 1 and paths[0].name in EXTRA_NAMES:
        return 40 + EXTRA_NAMES.index(paths[0].name)
    suffixes = {p.suffix for p in paths}
    if len(suffixes) == 1:
        suffix = suffixes.pop()
        if suffix in EXTENSIONS:
            return 20 + EXTENSIONS.index(suffix)
    return 0


def describe(files, *, names=False):
    """Return [folder, kind, count] as integer codes for the given paths."""
    paths = [PurePosixPath(f) for f in files]
    return [_folder(paths), _kind(paths, names), len(files)]
