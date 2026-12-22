import hashlib
import json
import logging
import os
import re
import stat
import tempfile
from contextlib import contextmanager
from typing import Iterator

import session_scope


_LOG = logging.getLogger(__name__)
_VERSION = 'peer-cwd-v1'


def _name(role):
    if not isinstance(role, dict) or role.get('provider') != 'claude':
        return None
    label = role.get('role')
    task_id = role.get('task_id')
    if label not in ('work', 'review', 'final'):
        return None
    if not isinstance(task_id, str) or not task_id:
        return None
    session = session_scope.session()
    if not isinstance(session, str) or re.fullmatch('[0-9a-f]{64}', session) is None:
        return None
    payload = json.dumps([_VERSION, session, label, task_id], ensure_ascii=True)
    return _VERSION + '-' + hashlib.sha256(payload.encode('ascii')).hexdigest()


def _private(info, uid):
    return (stat.S_ISDIR(info.st_mode) and info.st_uid == uid
            and stat.S_IMODE(info.st_mode) == 0o700)


def _identity(info):
    return info.st_dev, info.st_ino


def _parent(uid):
    path = os.path.realpath(tempfile.gettempdir())
    info = os.lstat(path)
    if stat.S_ISDIR(info.st_mode) and info.st_mode & stat.S_IWOTH:
        home = os.environ.get('HOME')
        if not home or not os.path.isabs(home):
            raise OSError('No private parent')
        path = os.path.realpath(home)
        info = os.lstat(path)
    if not _private(info, uid):
        raise OSError('No private parent')
    return path, info


def _remove(fd, name, identity):
    try:
        if identity is None:
            raise OSError('Unknown directory identity')
        info = os.lstat(name, dir_fd=fd)
        if not stat.S_ISDIR(info.st_mode) or _identity(info) != identity:
            raise OSError('Directory replaced')
        # rmdir checks emptiness and never recursively removes children.
        os.rmdir(name, dir_fd=fd)
    except Exception:
        _LOG.warning('Unable to safely remove peer cwd')


def _close(fd):
    try:
        os.close(fd)
    except OSError:
        _LOG.warning('Unable to close peer cwd parent')


def _prepare(role):
    fd = None
    created = False
    identity = None
    name = None
    try:
        name = _name(role)
        if name is None:
            return None
        uid = os.getuid()
        parent, expected = _parent(uid)
        fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        opened = os.fstat(fd)
        if not _private(opened, uid) or _identity(opened) != _identity(expected):
            raise OSError('Parent replaced')
        os.mkdir(name, 0o700, dir_fd=fd)
        created = True
        info = os.lstat(name, dir_fd=fd)
        identity = _identity(info)
        if not _private(info, uid):
            raise OSError('Unexpected directory permissions')
        if _identity(os.lstat(parent)) != _identity(opened):
            raise OSError('Parent replaced')
        return os.path.join(parent, name), fd, name, identity
    except Exception:
        # Setup failures fall back without exposing session, task, or path data.
        _LOG.debug('Peer cwd setup unavailable; using an ordinary temporary directory')
        if created:
            _remove(fd, name, identity)
        if fd is not None:
            _close(fd)
        return None


@contextmanager
def directory(role) -> Iterator[str]:
    '''Yield a fresh cwd, using a session-derived name when safely available.'''
    prepared = _prepare(role)
    if prepared is None:
        with tempfile.TemporaryDirectory() as path:
            yield path
        return
    path, fd, name, identity = prepared
    try:
        yield path
    finally:
        _remove(fd, name, identity)
        _close(fd)
