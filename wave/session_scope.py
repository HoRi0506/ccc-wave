"""One private, explicitly selected workspace per conversation. Never store a raw session ID."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile

from scope_paths import selected_paths

BASE = Path.home() / 'Library/Application Support/CCC/scopes'


def session():
    thread = os.getenv('CODEX_THREAD_ID')
    label = thread or os.getenv('CCC_SESSION_ID')
    if not label or not label.strip():
        return None
    kind = 'thread:' if thread else 'session:'
    return hashlib.sha256(os.fsencode(kind + label)).hexdigest()


def location(create=False):
    key = session()
    if not key:
        raise ValueError('no session identity; use a Codex thread or set a unique CCC_SESSION_ID')
    parent = Path.home()
    for part in BASE.relative_to(parent).parts:
        parent /= part
        if create:
            parent.mkdir(mode=0o700,exist_ok=True)
        if not os.path.lexists(parent):
            break
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError('unsafe session directory')
    return BASE / (key+'.json')


def read():
    if not session():
        return None
    path = location()
    if not os.path.lexists(path):
        return None
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or info.st_nlink != 1 or info.st_size > 131072):
        raise ValueError('unsafe session file')
    record = json.loads(path.read_bytes())
    if not isinstance(record,dict) or record.get('session') != session():
        raise ValueError('invalid session file')
    return record


def identities(base, names):
    result = []
    for path in [base, *(base / name for name in names)]:
        info = path.stat()
        result.append([info.st_dev,info.st_ino])
    return result


def active():
    record = read()
    if record is not None:
        root = Path(record['workspace'])
        if (not root.is_absolute() or root.resolve(strict=True) != root
                or selected_paths(root,record['folders']) != record['folders']
                or identities(root,record['folders']) != record['directories']):
            raise ValueError('selected folders changed; repeat csetup select')
    return record


def public(record):
    if record is None:
        return {'state':'unscoped','folders':[]}
    return dict(state='selected',workspace=record['workspace'],folders=record['folders'])


def configure(action, args):
    if action=='scope' and not args:
        return public(active())
    if not args:
        raise ValueError('expected workspace')
    root = Path(args[0]).resolve(strict=True)
    if not root.is_dir() or root in (Path.home().resolve(),Path(root.anchor)):
        raise ValueError('choose a workspace directory')
    if action=='clear-scope' and len(args)==1:
        if (read() or {}).get('workspace')!=str(root):
            raise ValueError('workspace mismatch')
        location().unlink()
        return public(None)
    if action!='select':
        raise ValueError('expected select ROOT FOLDER... | scope | clear-scope ROOT')
    names = selected_paths(root,args[1:])
    record = dict(session=session(),workspace=str(root),folders=names,
                  directories=identities(root,names))
    path = location(create=True)
    old = read()
    if old and all(old.get(k)==v for k,v in record.items()):
        return public(old)
    record['revision'] = secrets.token_hex(16)
    raw = json.dumps(record,ensure_ascii=False).encode()
    if len(raw)>131072:
        raise ValueError('selection too large')
    with tempfile.NamedTemporaryFile(dir=BASE,delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
            os.replace(tmp,path)
        finally:
            tmp.unlink(missing_ok=True)
    return public(record)


def roots(record):
    return [Path(record['workspace'])/name for name in record['folders']]


def allowed(root, record):
    if record is not None and Path(root).resolve(strict=True) not in roots(record):
        raise ValueError('outside this session selection; use one selected folder as ROOT')


def binding(plan, folder):
    record = active() if plan.get('mode')=='code' else None
    if record:
        allowed(plan['root'],record)
        if folder.resolve().is_relative_to(Path(record['workspace'])):
            raise ValueError('keep runs outside the selected workspace')
    return {'session':session(), 'selection':record}


def guard_legacy(args):
    if args[:1]==['wave'] or args[:2] in (['csetup','logging'],['csetup','dashboard'],
                                        ['csetup','subscription-status']):
        return
    if read() is not None:
        raise ValueError('selection active; use the portable wave path for each selected folder')
