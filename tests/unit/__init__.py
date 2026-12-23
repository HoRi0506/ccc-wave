"""Test the installed import layout without requiring a build or changing HOME."""
import atexit
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tools' / name) for name in ('packaging', 'storage', 'dashboard')]
from layout import modules

_space = tempfile.TemporaryDirectory()
atexit.register(_space.cleanup)
RUNTIME = Path(_space.name)
for source in modules(ROOT / 'wave'):
    shutil.copyfile(source, RUNTIME / source.name)
shutil.copytree(ROOT / 'wave/planning/roles', RUNTIME / 'roles')
shutil.copytree(ROOT / 'wave/skills/agents', RUNTIME / 'skills')
sys.path[:0] = [str(RUNTIME), str(ROOT / 'tests/installed')]
# Reference-only legacy modules: searched last and never copied into RUNTIME.
sys.path.append(str(ROOT / 'tests' / 'oracle'))
