"""Per-root installation checkpoints. Never remove or overwrite partial tools."""
from contextlib import contextmanager
import fcntl
import json
import os
import secrets
import tempfile

from completion import persist
from plan import require
from run_snapshot import private_dir, read
from setup_resume import decide


@contextmanager
def exclusive(receipt):
    private_dir(receipt.parent)
    fd = os.open(receipt.with_suffix('.lock'), os.O_CREAT | os.O_RDONLY | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('project setup is already running') from None
        yield fd
    finally:
        os.close(fd)


def identity(folder):
    require(folder.is_dir() and folder.resolve() == folder, 'setup folder changed')
    info = folder.stat()
    require(info.st_uid == os.getuid() and not info.st_mode & 0o022, 'unsafe setup directory')
    return [info.st_dev, info.st_ino]


def start(receipt, folder, stage):
    target = folder/'ccc-node' if stage == 'node' else folder
    if stage in ('env', 'node'):
        target.mkdir(mode=0o700)
    persist(receipt.with_suffix('.pending'), dict(
        name=folder.name, stage=stage, target=identity(target),
        environment=identity(folder), attempt=secrets.token_hex(16)))


def pending(receipt, root, state, binary):
    path = receipt.with_suffix('.pending')
    if not os.path.lexists(path):
        return None
    private_dir(path.parent)
    item = json.loads(read(path, 2048))
    require(isinstance(item, dict) and item.get('name') in ('.venv', 'venv')
            and item.get('stage') in ('env', 'node', 'package'), 'invalid setup checkpoint')
    folder, stage = root/item['name'], item['stage']
    target = folder/'ccc-node' if stage == 'node' else folder
    owned = identity(folder) == item.get('environment') and identity(target) == item.get('target')
    valid = state(folder) == 'valid' if stage == 'env' else (
        bool(binary(folder, 'pyright')) if stage == 'node' else False)
    action = decide(stage, owned, valid, False)
    require(action != 'hold', 'setup target replaced, inspect before resuming')
    return dict(item, action=action)


def preserve(root, item):
    if not item or item['action'] != 'preserve':
        return None
    folder = root/item['name']
    target = folder/'ccc-node' if item['stage'] == 'node' else folder
    require(identity(folder) == item['environment'] and identity(target) == item['target'],
            'setup target changed')
    parent = tempfile.mkdtemp(prefix='.ccc-incomplete-', dir=str(root))
    return str(target.rename(root/os.path.basename(parent)/target.name))
