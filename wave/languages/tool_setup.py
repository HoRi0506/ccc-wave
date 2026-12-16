"""Plan fixed tool installs. Never consume installer arguments from a project or a reply."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import subprocess
import sys
import secrets
import tempfile

import session_scope as scope
from tool_paths import BASE, NPM, ensure_private
from tool_probe import SAMPLES, environment, find, inspect, probe

FORMULAE = {'node':'node','clangd':'llvm','clang':'llvm','jdk':'openjdk@25',
            'cmake':'cmake','go':'go','gopls':'gopls','jdtls':'jdtls',
            'gradle':'gradle','maven':'maven','rust-analyzer':'rust-analyzer',
            'cargo':'rust','clippy':'rust'}


def recipe(root, key):
    prefix = BASE / key
    if key in NPM:
        npm = find(root,'npm')
        if not npm or not find(root,'node'):
            return [], 'install Node.js with npm first, then rescan'
        if os.path.lexists(prefix):
            return [], 'managed directory exists; inspect before repairing'
        return [[npm,'install','--prefix',str(prefix),'--ignore-scripts','--no-audit',
                 '--no-fund','--no-save','--package-lock=false',*NPM[key]]], 'private npm prefix'
    if key in ('pytest','ruff'):
        if os.path.lexists(prefix):
            return [], 'managed environment exists; inspect before repairing'
        return [[sys.executable,'-I','-m','venv',str(prefix)],
                [str(prefix/'bin/python3'),'-I','-m','pip','--isolated','install',
                 '--only-binary=:all:','--disable-pip-version-check',key]], 'private Python environment'
    if key in ('clippy','rust-analyzer') and find(root,'rustup'):
        return [[find(root,'rustup'),'component','add',key]], 'current user Rust toolchain'
    brew = find(root,'brew')
    if key in FORMULAE and brew:
        return [[brew,'install','--formula','homebrew/core/'+FORMULAE[key]]], 'shared prefix and dependencies'
    return [], 'manual setup needed; check package manager and Apple developer tools'


def describe(root, selected=()):
    record = scope.active()
    scope.allowed(root,record)
    scan, names = inspect(root)
    if not set(selected) <= set(names) or len(set(selected)) != len(selected):
        raise ValueError('select unique tools from this project')
    rows = {}
    actions = []
    for name in names:
        row = rows[name] = probe(root,name)
        if row['state'] in ('missing','unavailable'):
            commands, note = recipe(root,name)
            row.update(commands=commands, scope=note)
            if name in selected:
                if not commands:
                    raise ValueError('selected tool needs manual setup')
                for cmd in commands:
                    if cmd not in actions:
                        actions.append(cmd)
        elif name in selected:
            raise ValueError('selection changed; check tools again')
    report = dict(project=str(root),scan=scan,tools=rows,selected=sorted(selected),actions=actions)
    if not selected and 'python3' in names:
        from project_environment import preview
        try:
            report['project_environment'] = preview(root)
        except (ValueError, OSError, RuntimeError):
            report['project_environment'] = dict(state='anchor', actions=[],
                                                 reason='inspect local environment')
    if actions:
        # Bind consent to resolved installers as well as project, scope, and ordered argv.
        report['installers'] = {}
        for cmd in actions:
            path = Path(cmd[0])
            if path.is_file():
                info = path.stat()
                report['installers'][str(path)] = [str(path.resolve()),info.st_ino,
                                                     info.st_size,info.st_mtime_ns]
        raw = json.dumps([report,scope.session(),record],sort_keys=True).encode()
        report['approval'] = hashlib.sha256(raw).hexdigest()
    return report


def apply(root, selected, approval):
    report = describe(root,selected)
    if not selected or not report['actions'] or not hmac.compare_digest(
            approval, report['approval']):
        raise ValueError('approval missing or stale; review a new selection')
    ensure_private()
    env = environment(root)
    # Reserve just the destination we are about to touch. An interrupted install
    # must not poison the managed PATH or pre-create later, unattempted packages.
    codes = []
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        for command in report['actions']:
            current = next((BASE/key for key in selected
                            if command in report['tools'][key]['commands']
                            and (key in NPM or key in ('pytest','ruff'))), None)
            if current and str(current) in command:
                current.mkdir(mode=0o700)
            try:
                code = subprocess.run(command, cwd=tmp, env=env, stdin=subprocess.DEVNULL,
                                      stdout=sys.stderr).returncode
            except OSError:
                code = -1
            codes.append(code)
            if code:
                if current and current.is_dir() and not current.is_symlink():
                    dest = BASE / ('.failed-' + current.name + '-' + secrets.token_hex(5))
                    current.rename(dest)
                    failures.append(str(dest))
                break
    checked = {name:probe(root,name,semantic=True) for name in selected}
    success = not any(codes) and all(r['state']=='verified' for r in checked.values())
    return dict(state='verified' if success else 'anchor',exit_codes=codes,
                checked=checked,failed_paths=failures,after=describe(root))


def verify(root,tail):
    _, names = inspect(root)
    if not set(tail) <= set(names):
        raise ValueError('unknown tools')
    checked = {name:probe(root,name,semantic=True) for name in tail or names}
    ok = all(r['state']=='verified' for r in checked.values()) and checked
    return dict(state='verified' if ok else 'anchor',checked=checked)


def main(args):
    try:
        if args[0] in ('select','scope','clear-scope'):
            print(json.dumps(scope.configure(args[0],args[1:]),ensure_ascii=False))
            return 0
        action, folder, *tail = args
        root = Path(folder).resolve(strict=True)
        if not root.is_dir() or root == root.parent or root == Path.home().resolve():
            raise ValueError('choose a project directory')
        record = scope.active()
        if record and str(root)==record['workspace'] and not tail and action in ('tools','verify-tools'):
            reports = {}
            for name in record['folders']:
                child = root/name
                reports[name] = describe(child) if action=='tools' else verify(child,[])
            failed = any(r.get('state')=='anchor' for r in reports.values())
            print(json.dumps(dict(selection=scope.public(record),projects=reports),ensure_ascii=False))
            return 2 if failed else 0
        scope.allowed(root,record)
        if action == 'install-tools' and len(tail)==2 and tail[1]=='project-env':
            from project_environment import install
            result = install(root,tail[0])
        elif action == 'tools' and tail==['project-env']:
            from project_environment import preview
            result = preview(root)
        elif action == 'tools':
            result = describe(root,tail)
        elif action == 'verify-tools':
            result = verify(root,tail)
        elif action == 'install-tools' and len(tail)>=2:
            result = apply(root,tail[1:],tail[0])
        else:
            raise ValueError('expected tools ROOT [IDs], install-tools ROOT APPROVAL IDs or verify-tools ROOT')
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 2 if result.get('state')=='anchor' else 0
    except (ValueError,OSError,RuntimeError) as exc:
        print(json.dumps(dict(state='anchor',reason=str(exc))))
        return 2
