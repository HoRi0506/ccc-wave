"""Root-specific, consent-bound Python tools. Never add a project to PATH."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from completion import persist
from environment_choice import choose
from plan import digest, require
from run_snapshot import private_dir, read
import session_scope
import tool_paths

NAMES = ('python3', 'pytest', 'ruff', 'pyright')
SERVER = 'ccc-node/node_modules/.bin/pyright-langserver'


def state(folder):
    if not os.path.lexists(folder):
        return 'absent'
    for item in (folder, folder/'bin'):
        if (not item.is_dir() or item.is_symlink() or item.stat().st_uid != os.getuid()
                or item.stat().st_mode & 0o022):
            return 'unsafe'
    cfg = folder/'pyvenv.cfg'
    python = folder/'bin/python3'
    if not cfg.is_file() or cfg.is_symlink() or not python.is_file() or not os.access(python, os.X_OK):
        return 'unsafe'
    return 'valid'


def location(root):
    return tool_paths.BASE / ('env-'+hashlib.sha256(os.fsencode(root)).hexdigest()+'.json')


def stamp(path):
    info = path.stat()
    return [str(path.resolve()), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def binary(folder, key):
    file = folder / (SERVER if key == 'pyright' else 'bin/'+key)
    if not file.is_file() or not os.access(file, os.X_OK):
        return None
    if key != 'python3' and not file.resolve().is_relative_to(folder):
        return None
    return file


def active(root, key):
    root = Path(root)
    receipt = location(root)
    if key not in NAMES or not receipt.exists():
        return None
    try:
        private_dir(receipt.parent)
        data = json.loads(read(receipt, 8192))
        if data['name'] not in ('.venv', 'venv'):
            return None
        folder = root/data['name']
        if state(folder) != 'valid' or data['cfg'] != stamp(folder/'pyvenv.cfg'):
            return None
        exe = binary(folder, key)
        if exe and data['tools'].get(key) == stamp(exe):
            return str(exe)
    except (ValueError, TypeError, OSError, KeyError, AttributeError, RuntimeError):
        pass
    return None


def preview(root):
    from tool_probe import find, inspect
    session_scope.allowed(root, session_scope.active())
    _, requested = inspect(root)
    if 'python3' not in requested:
        return dict(state='not_required', actions=[])
    uv = find(root, 'uv')
    choice = choose({k:state(root/k) for k in ('.venv','venv')}, bool(uv))
    require(choice, 'unsafe or incomplete Python environment, inspect before setup')
    name, method = choice
    folder = root/name
    python = str(folder/'bin/python3')
    actions, blocked = [], []
    if method == 'uv':
        actions.append([uv,'venv','--no-config','--no-project','--no-python-downloads',
                        '--python',sys.executable,str(folder)])
    elif method == 'venv':
        actions.append([sys.executable,'-I','-m','venv',str(folder)])
    for key in ('pytest','ruff'):
        if key not in requested or binary(folder,key):
            continue
        if uv:
            actions.append([uv,'pip','install','--no-config','--no-python-downloads',
                            '--python',python,'--only-binary',':all:',key])
        else:
            actions.append([python,'-I','-m','pip','--isolated','install',
                            '--disable-pip-version-check','--only-binary=:all:',key])
    if not binary(folder,'pyright'):
        prefix = folder/'ccc-node'
        npm = find(root,'npm')
        if not npm or not find(root,'node'):
            blocked.append('node and npm required for pyright')
        elif os.path.lexists(prefix):
            blocked.append('inspect existing ccc-node before repair')
        else:
            actions.append([npm,'install','--prefix',str(prefix),'--ignore-scripts',
                            '--no-audit','--no-fund','--no-save','--package-lock=false','pyright'])
    tools = [key for key in NAMES if key in requested]
    report = dict(root=str(root), environment=name, method=method, actions=actions,
                  tools=tools, blocked=blocked, state='planned')
    if not actions and not blocked and all(active(root,k) for k in tools):
        report['state'] = 'configured'
    else:
        pins = [stamp(Path(cmd[0])) for cmd in actions if Path(cmd[0]).is_file()]
        pins += [stamp(p) for p in [folder/'pyvenv.cfg',*(binary(folder,k) for k in tools)]
                 if p and p.is_file()]
        report['approval'] = digest([report, pins, session_scope.session(), session_scope.active()])
    return report


def install(root, approval):
    from tool_probe import environment, probe
    report = preview(root)
    require(approval and report.get('approval') == approval, 'review current project environment')
    require(not report['blocked'], 'resolve missing prerequisites before installing')
    folder = root/report['environment']
    tool_paths.ensure_private()
    env = environment(root)
    with tempfile.TemporaryDirectory() as tmp:
        for i, cmd in enumerate(report['actions']):
            if i == 0 and report['method'] != 'reuse':
                folder.mkdir(mode=0o700)
            else:
                require(state(folder) == 'valid', 'environment changed')
            if '--prefix' in cmd:
                (folder/'ccc-node').mkdir(mode=0o700)
            result = subprocess.run(cmd, cwd=tmp, env=env, stdin=subprocess.DEVNULL,
                                    stdout=sys.stderr)
            require(not result.returncode, 'environment setup failed, inspect before retry')
    require(state(folder) == 'valid', 'incomplete environment')
    tools = {k:stamp(path) for k in report['tools'] if (path := binary(folder,k))}
    persist(location(root), dict(name=folder.name,cfg=stamp(folder/'pyvenv.cfg'),tools=tools))
    checked = {k:probe(root,k,semantic=True) for k in tools}
    ok = not report['blocked'] and len(tools)==len(report['tools']) and all(
        row['state']=='verified' for row in checked.values())
    return dict(state='verified' if ok else 'anchor', checked=checked,
                blocked=report['blocked'], environment=str(folder))
