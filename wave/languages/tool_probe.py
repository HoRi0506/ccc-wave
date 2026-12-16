"""Inventory and on-demand verification. No project scripts or project manifests are executed."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import language
from tool_paths import pytest_python, paths
from requirements_map import required

BIN = {'jdk':'javac', 'maven':'mvn', 'pyright':'pyright-langserver','clippy':'cargo-clippy'}
SAMPLES = {
    'pyright': ('demo.py', 'def answer(): return 42\nprint(answer())\n'),
    'clangd': ('demo.cpp', 'int answer(){return 42;}\nint main(){return answer();}\n'),
    'typescript-language-server': ('demo.ts','function answer(){return 42;}\nconsole.log(answer());\n'),
    'jdtls': ('Demo.java','public class Demo { static int answer(){return 42;} int a=answer(); }'),
    'rust-analyzer': ('lib.rs','pub fn answer() -> u32 {42}\n'),
    'gopls': ('demo.go','package demo\nfunc Answer() int {return 42}\n'),
}


def wants_pytest(root):
    markers = re.compile(rb'(?m)^(?:from pytest |import pytest|(?:async )?def test_)')
    names = {'pytest.ini','conftest.py','requirements.txt','pyproject.toml','setup.cfg','tox.ini'}
    for path in language.files(root):
        if path.name not in names and not (path.name.startswith('test') or path.name.endswith('_test.py')):
            continue
        if path.stat().st_size > 524288:
            continue
        if path.name in ('pytest.ini','conftest.py'):
            return True
        data = path.read_bytes()
        if (path.name in names and re.search(rb'\bpytest\b',data)) or markers.search(data):
            return True
    return False


def inspect(root):
    scan = language.scan(root)
    ids = required(scan, pytest=wants_pytest(root))
    if 'python3' in ids:
        for item in scan['build_files']:
            file = root/item
            if file.name == 'ruff.toml' or (file.name in ('pyproject.toml','requirements.txt')
                    and file.stat().st_size < 524288 and re.search(rb'\bruff\b',file.read_bytes())):
                ids.append('ruff')
                break
    if 'pyright' in ids and 'node' not in ids and not find(root,'pyright-langserver'):
        ids.append('node')
    return scan, sorted(ids)


def environment(root):
    env = {key:os.environ[key] for key in ('HOME','USER','LANG','TMPDIR','JAVA_HOME','RUSTUP_HOME')
           if key in os.environ}
    env.update(PATH=os.pathsep.join(paths(root)), RUSTUP_AUTO_INSTALL='0', GOTOOLCHAIN='local',
               GOPROXY='off', PYTHONNOUSERSITE='1', HOMEBREW_NO_AUTO_UPDATE='1',
               HOMEBREW_NO_ANALYTICS='1', HOMEBREW_NO_INSTALL_CLEANUP='1')
    return env


def find(root, name):
    return language.tool(root,environment(root),name)


def probe(root, name, semantic=False):
    exe = find(root, BIN.get(name,name))
    if name == 'pytest':
        exe = pytest_python() or sys.executable
    if name == 'python3':
        exe = sys.executable
    from project_environment import active
    local = active(root, name)
    if local and name == 'pytest':
        local = active(root, 'python3')
    exe = local or exe
    if not exe:
        return {'state':'missing'}
    result = dict(path=str(exe), state='found')
    if name in SAMPLES and not semantic and name != 'rust-analyzer':
        return result
    with tempfile.TemporaryDirectory() as d:
        test = Path(d).resolve()
        if name in SAMPLES and semantic:
            filename, body = SAMPLES[name]
            (test/filename).write_text(body)
            if name == 'gopls':
                (test/'go.mod').write_text('module example.org/demo\n\ngo 1.22\n')
            if name == 'rust-analyzer':
                (test/'Cargo.toml').write_text('[package]\nname="demo"\nversion="0.1.0"\n[lib]\npath="lib.rs"\n')
            data = language.query(test,filename,'symbols',1,1,env=environment(root), server=local)
            return dict(result,state='verified' if data.get('engine')=='lsp' else 'unverified',
                        check=data.get('reason','lsp'))
        cmd = [exe, 'version' if name == 'go' else '--version']
        if name == 'pytest':
            cmd = [exe,'-I','-m','pytest','--version']
        try:
            run = subprocess.run(cmd,cwd=test,env=environment(root),stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
            if run.returncode:
                result['state'] = 'unavailable'
            elif name not in SAMPLES:
                result['state'] = 'verified'
        except (OSError, subprocess.TimeoutExpired):
            result['state'] = 'unavailable'
        return result
