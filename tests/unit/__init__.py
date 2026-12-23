"""Test the installed import layout without changing HOME or the user's installation.

The queue runs in the compiled library, so it is always built from this checkout
into the temporary layout that native_metrics resolves relative to its own file.
"""
import atexit
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tools' / name) for name in ('packaging', 'storage', 'dashboard')]
from layout import modules

_space = tempfile.TemporaryDirectory()
atexit.register(_space.cleanup)
RUNTIME = Path(_space.name) / 'scripts' / 'wave'
RUNTIME.mkdir(parents=True)
_library = (Path(_space.name) / 'target' / 'ccc-shared' /
            ('libccc_metrics.dylib' if sys.platform == 'darwin' else 'libccc_metrics.so'))
_library.parent.mkdir(parents=True)
subprocess.run(['rustc', '--edition=2024', '--crate-type', 'cdylib',
                str(ROOT / 'src' / 'lib.rs'), '-o', str(_library)], check=True)
for source in modules(ROOT / 'wave'):
    shutil.copyfile(source, RUNTIME / source.name)
shutil.copytree(ROOT / 'wave/planning/roles', RUNTIME / 'roles')
shutil.copytree(ROOT / 'wave/skills/agents', RUNTIME / 'skills')
sys.path[:0] = [str(RUNTIME), str(ROOT / 'tests/installed')]
# Reference-only legacy modules: searched last and never copied into RUNTIME.
sys.path.append(str(ROOT / 'tests' / 'oracle'))
