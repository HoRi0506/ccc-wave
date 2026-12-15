"""Share managed user tools between setup, semantic navigation and tests."""
import os
from pathlib import Path
import stat

BASE = Path.home() / 'Library/Application Support/CCC/tools'
NPM = {'pyright': ['pyright'], 'typescript-language-server': ['typescript-language-server', 'typescript@6']}


def ensure_private():
    current = Path.home()
    for name in BASE.relative_to(current).parts:
        current /= name
        current.mkdir(exist_ok=True, mode=0o700)
        info = current.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError('unsafe tools directory')


def paths(root):
    managed = [BASE / name / 'node_modules/.bin' for name in NPM]
    managed.append(BASE/'ruff/bin')
    defaults = [Path('/opt/homebrew/bin'), Path('/usr/local/bin'), Path.home()/'.cargo/bin']
    configured = [Path(item) for item in os.get_exec_path()]
    extra = []
    for prefix in ('/opt/homebrew', '/usr/local'):
        extra.extend(Path(prefix)/'opt'/package/'bin' for package in ('openjdk@25','llvm'))
    result = []
    java = [Path(os.environ['JAVA_HOME'])/'bin'] if os.environ.get('JAVA_HOME') else []
    system = [path for path in configured if path == Path('/usr/bin')]
    local = [path for path in configured if path not in system]
    for directory in managed + java + local + defaults + extra + system:
        if directory.is_absolute() and directory.is_dir() and not directory.resolve().is_relative_to(root):
            result.append(str(directory))
    return list(dict.fromkeys(result))


def pytest_python():
    python = BASE / 'pytest/bin/python3'
    if python.is_file() and (python.parent/'pytest').is_file():
        return str(python)
    return None
