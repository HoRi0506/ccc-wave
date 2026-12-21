"""Trusted local application with retained backups and guarded rollback."""

from contextlib import contextmanager
import json
import os
import secrets
import stat

_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def _anchor(path):
    path = os.fspath(path)
    if not isinstance(path, str) or not os.path.isabs(path):
        raise ValueError('absolute path required')
    # Trusted absolute anchors may have symlink ancestors, as on macOS.
    return os.open(path, _DIR)


def _token(info):
    return (info.st_dev, info.st_ino, stat.S_IMODE(info.st_mode),
            info.st_mtime_ns, info.st_size)


def _read(parent, name, single=True):
    try:
        fd = os.open(name, _READ, dir_fd=parent)
    except FileNotFoundError:
        return None
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or (single and before.st_nlink != 1):
            raise ValueError('unsafe file: ' + name)
        data = b''.join(iter(lambda: os.read(fd, 65536), b''))
        after = os.fstat(fd)
        if (_token(before), before.st_ctime_ns, before.st_nlink) != (
                _token(after), after.st_ctime_ns, after.st_nlink):
            raise ValueError('file changed while reading: ' + name)
        return data, _token(after)
    finally:
        os.close(fd)


def _write(parent, name, data, mode):
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                 0o600, dir_fd=parent)
    identity, written = _token(os.fstat(fd))[:2], 0
    try:
        while written < len(data):
            count = os.write(fd, memoryview(data)[written:])
            if count <= 0:
                raise OSError('short write')
            written += count
        os.fchmod(fd, mode)
        os.fsync(fd)
        return _token(os.fstat(fd))
    except BaseException:
        current = _read(parent, name)
        if current is not None:
            if current[1][:2] != identity or current[0] != data[:written]:
                raise ValueError('cleanup conflict: ' + name)
            os.unlink(name, dir_fd=parent)
            os.fsync(parent)
        raise
    finally:
        os.close(fd)


def _persist(parent, name, value, replace=False):
    data = (json.dumps(value, ensure_ascii=True, sort_keys=True) + '\n').encode('utf-8')
    temporary = 'outcome-' + secrets.token_hex(16) if replace else name
    _write(parent, temporary, data, 0o600)
    if replace:
        os.replace(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
    os.fsync(parent)


class _State:
    def __init__(self, before, after, creates):
        self.before, self.after, self.creates = before, after, creates
        self.initial, self.changes, self.directories = {}, [], []
        self.root = self.run = self.backup = None


def _validate(originals, files, creates, check):
    if not isinstance(originals, dict) or not isinstance(files, dict):
        raise ValueError('text dictionaries required')
    if not isinstance(creates, set) or not callable(check):
        raise ValueError('invalid creates or check')
    before, after = {}, {}
    for source, target in ((originals, before), (files, after)):
        for name, content in source.items():
            if (not isinstance(name, str) or not name or '\\' in name
                    or '\x00' in name
                    or any(p in ('', '.', '..') for p in name.split('/'))):
                raise ValueError('invalid relative path')
            name.encode('utf-8')
            if not isinstance(content, str):
                raise ValueError('UTF-8 text required')
            target[name] = content.encode('utf-8')
    if not creates <= after.keys() or not after.keys() <= before.keys():
        raise ValueError('invalid file subsets')
    if any(before[name] != b'' for name in creates):
        raise ValueError('created files require empty originals')
    return _State(before, after, set(creates))


@contextmanager
def _parent(state, name, make=False):
    fd, parts = os.dup(state.root), name.split('/')
    try:
        for index, part in enumerate(parts[:-1]):
            made = False
            try:
                child = os.open(part, _DIR, dir_fd=fd)
            except FileNotFoundError:
                if not make:
                    raise
                os.mkdir(part, 0o755, dir_fd=fd)
                made = True
                child = os.open(part, _DIR, dir_fd=fd)
            if made:
                state.directories.append(('/'.join(parts[:index + 1]),
                                          _token(os.fstat(child))[:2]))
            previous, fd = fd, child
            try:
                if made:
                    os.fsync(previous)
            finally:
                os.close(previous)
        yield fd, parts[-1]
    finally:
        os.close(fd)


def _inspect(state, name):
    try:
        with _parent(state, name) as (fd, base):
            return _read(fd, base)
    except FileNotFoundError:
        return None


def _install(state, name, data, mode, expected, create=False, record=False):
    with _parent(state, name, make=create) as (fd, base):
        temporary, token = '.apply-' + secrets.token_hex(16), None
        try:
            token = _write(fd, temporary, data, mode)
            with _parent(state, name) as (fresh, unused):
                if _token(os.fstat(fresh))[:2] != _token(os.fstat(fd))[:2]:
                    raise ValueError('parent changed: ' + name)
            if _read(fd, base) != expected:
                raise ValueError('publication conflict: ' + name)
            if create:
                os.link(temporary, base, src_dir_fd=fd, dst_dir_fd=fd,
                        follow_symlinks=False)
            else:
                os.replace(temporary, base, src_dir_fd=fd, dst_dir_fd=fd)
            if record:
                state.changes.append((name, token))
            os.fsync(fd)
        finally:
            if token is not None:
                current = _read(fd, temporary, single=False)
                if current is not None:
                    if current != (data, token):
                        raise ValueError('temporary cleanup conflict: ' + name)
                    os.unlink(temporary, dir_fd=fd)
                    os.fsync(fd)


def _verify(state):
    for name, token in state.changes:
        if _inspect(state, name) != (state.after[name], token):
            raise ValueError('edited file changed: ' + name)


def _prepare(state):
    for name, content in state.before.items():
        current = _inspect(state, name)
        if name in state.creates:
            if current is not None:
                raise ValueError('create collision: ' + name)
        elif current is None or current[0] != content:
            raise ValueError('original mismatch: ' + name)
        state.initial[name] = current
    entries = []
    for index, name in enumerate(sorted(state.after)):
        mode = 0o600 if name in state.creates else state.initial[name][1][2]
        backup = str(index) + '.bak'
        _write(state.backup, backup, state.before[name], 0o600)
        entries.append({'name': name, 'backup': backup, 'mode': mode})
    _persist(state.backup, 'manifest.json',
             {'files': entries, 'creates': sorted(state.creates)})
    return entries


def _rollback_action(created, matches):
    """1 restore, 2 unlink, 0 conflict; native answer must equal the rule."""
    expected = (2 if matches else 0) if created else 1
    try:
        from native_metrics import call
        answer = call('ccc_rollback', 1 if created else 0, 1 if matches else 0)
    except Exception:
        return expected
    if type(answer) is int and answer == expected:
        return answer
    return expected


def _rollback_file(state, name, token):
    expected = (state.after[name], token)
    if _rollback_action(name in state.creates, False) == 1:
        _install(state, name, state.before[name], state.initial[name][1][2], expected)
        return
    with _parent(state, name) as (fd, base):
        matches = not (_read(fd, base) != expected)
        if _rollback_action(True, matches) != 2:
            raise ValueError('rollback conflict: ' + name)
        os.unlink(base, dir_fd=fd)
        os.fsync(fd)


def _cleanup_directories(state, conflicts):
    for name, identity in reversed(state.directories):
        try:
            with _parent(state, name) as (fd, base):
                info = os.stat(base, dir_fd=fd, follow_symlinks=False)
                if not stat.S_ISDIR(info.st_mode) or _token(info)[:2] != identity:
                    raise ValueError('directory changed')
                os.rmdir(base, dir_fd=fd)
                os.fsync(fd)
        except FileNotFoundError:
            pass
        except BaseException:
            conflicts.append(name + '/')


def _failure(state, error):
    conflicts = []
    if state is not None:
        for name, token in reversed(state.changes):
            try:
                _rollback_file(state, name, token)
            except BaseException:
                conflicts.append(name)
        _cleanup_directories(state, conflicts)
        if state.backup is not None:
            try:
                _persist(state.backup, 'outcome.json',
                         {'state': 'rollback_conflict' if conflicts else 'failed',
                          'reason': type(error).__name__, 'conflicts': conflicts}, True)
            except BaseException:
                conflicts.append('durable outcome')
    message = 'apply failed (' + type(error).__name__ + ')'
    if conflicts:
        message += '; rollback conflicts: ' + ', '.join(conflicts)
    return ValueError(message)


def commit(folder, root, originals, files, creates, check):
    """Apply reviewed UTF-8 text once; raise ValueError on every failure."""
    state = None
    try:
        state = _validate(originals, files, creates, check)
        state.run = _anchor(folder)
        os.mkdir('apply', 0o700, dir_fd=state.run)
        state.backup = os.open('apply', _DIR, dir_fd=state.run)
        os.fchmod(state.backup, 0o700)
        os.fsync(state.run)
        _persist(state.backup, 'outcome.json', {'state': 'preparing'}, True)
        state.root = _anchor(root)
        entries = _prepare(state)
        _persist(state.backup, 'outcome.json',
                 {'state': 'applying', 'files': sorted(state.after)}, True)
        for entry in entries:
            name = entry['name']
            _install(state, name, state.after[name], entry['mode'],
                     state.initial[name], create=name in state.creates, record=True)
        _verify(state)
        if check() is not True:
            raise ValueError('check failed')
        _verify(state)
        result = {'state': 'applied', 'files': sorted(state.after),
                  'creates': sorted(state.creates),
                  'backup': os.path.join(os.fspath(folder), 'apply')}
        _persist(state.backup, 'outcome.json', result, True)
        return result
    except BaseException as error:
        raise _failure(state, error) from error
    finally:
        if state is not None:
            for fd in (state.root, state.backup, state.run):
                if fd is not None:
                    os.close(fd)
