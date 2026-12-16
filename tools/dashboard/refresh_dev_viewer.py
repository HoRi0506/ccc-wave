"""Promote an explicitly built local viewer without installing or publishing CCC.

Run after building ccc_dashboard. The dev build must already own the active
listener. Never replace an installed release or infer ownership from a port.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BINARY = Path('target/ccc-shared/ccc_dashboard')


def managed(base):
    if base.resolve(strict=True) != base or not base.is_relative_to(ROOT/'target'):
        raise ValueError('expected a development-only wave directory')
    link = base/'current'
    old = link.resolve(strict=True)
    if (not link.is_symlink() or old.parent != base or not old.name.startswith('build-')
            or not (old/'.ccc-owned').is_file()):
        raise ValueError('unmanaged development build')
    for directory in (base, old):
        info = directory.stat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError('unsafe development build')
    return old


def point(dest):
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        link = Path(tmp)/'next'
        link.symlink_to(dest)
        os.replace(link, dest.parent/'current')


def promote(old, binary, upgrade, prepare=False):
    board = upgrade.dashboard
    viewer = board.shared_viewer()
    if not viewer or not board._server() or board.SERVER != old/BINARY:
        raise ValueError('viewer unavailable or unexpected runtime')
    pid = upgrade.owner(board.SERVER, viewer[1], 49364)
    if board.SERVER.read_bytes() == binary.read_bytes():
        return 'unchanged'
    if not prepare and upgrade.idle(viewer[0], False) is None:
        return 'busy'
    fd = board._shared_dir()
    try:
        return stage(old, binary, upgrade, fd, viewer, pid, prepare)
    finally:
        os.close(fd)


def stage(old, binary, upgrade, fd, viewer, pid, prepare):
    dest = Path(tempfile.mkdtemp(dir=old.parent, prefix='build-'))
    switched = False
    try:
        shutil.copytree(old, dest, dirs_exist_ok=True, symlinks=True)
        candidate = dest/BINARY
        if candidate.resolve() != candidate:
            raise ValueError('unexpected candidate path')
        shutil.copyfile(binary, candidate)
        candidate.chmod(0o700)
        # The Update button loads its admission checks from this build.
        helper = dest/'scripts/wave/viewer_upgrade.py'
        if helper.exists():
            if helper.resolve() != helper or not helper.is_file():
                raise ValueError('unexpected upgrade helper path')
            shutil.copyfile(ROOT/'wave/dashboard/viewer_upgrade.py', helper)
        if prepare:
            record = {'from':old.name, 'build':dest.name,
                      'sha256':hashlib.sha256(candidate.read_bytes()).hexdigest()}
            with tempfile.TemporaryDirectory(dir=old.parent) as tmp:
                ready = Path(tmp)/'ready'
                ready.write_text(json.dumps(record))
                os.replace(ready, old.parent/'.viewer-ready')
            return 'staged'
        upgrade.SCRIPTS = dest/'scripts'
        upgrade.dashboard.SERVER = candidate
        point(dest)
        switched = True
        if upgrade.handoff(fd, old/BINARY, viewer, pid):
            (old.parent/'.viewer-ready').unlink(missing_ok=True)
            return 'updated'
    except BaseException:
        # Once a handoff starts, retain both copies on an ambiguous exception.
        if not switched:
            shutil.rmtree(dest)
        raise
    point(old)
    shutil.rmtree(dest)
    return 'deferred'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path, nargs='?', help='default: build the local dashboard first')
    parser.add_argument('--base', type=Path, required=True, help='managed dev wave folder')
    parser.add_argument('--stage-only',action='store_true',help='prepare for the dashboard Update button')
    args = parser.parse_args()
    base = args.base.absolute()
    old = managed(base)
    if args.binary is None:
        engine = ROOT.parent/'ccc-orchestrator'
        subprocess.run(['cargo','build','--offline','--example','ccc_dashboard',
                        '--target-dir',str(engine/'target')],cwd=engine,check=True)
        args.binary = engine/'target/debug/examples/ccc_dashboard'
    binary = args.binary.resolve(strict=True)
    if not binary.is_file() or not os.access(binary, os.X_OK) or binary.stat().st_uid != os.getuid():
        raise ValueError('expected a local executable')
    sys.path[:0] = [str(ROOT/'wave/dashboard'), str(old/'scripts')]
    import viewer_upgrade
    with os.fdopen(os.open(base/'.lock', os.O_RDWR | os.O_NOFOLLOW), 'r+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if managed(base) != old:
            raise ValueError('development build changed')
        status = promote(old, binary, viewer_upgrade, args.stage_only)
        print('Dashboard:', status)
        return 0 if status in ('updated', 'unchanged', 'staged') else 1


if __name__ == '__main__':
    os.umask(0o077)
    sys.exit(main())
