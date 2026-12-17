"""Offline, synthetic-home parity test for two CCC installer binaries."""
import fcntl
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory

SKILLS = ('ccc', 'csetup', 'cready', 'crdy', 'cgo', 'cclose')


def tree(folder):
    return {str(p.relative_to(folder)): (stat.S_IMODE(p.stat().st_mode),
                                        hashlib.sha256(p.read_bytes()).digest() if p.is_file() else None)
            for p in folder.rglob('*')}


def exercise(binary, home):
    env = dict(HOME=str(home), PATH='/usr/bin:/bin')
    base = home/'Library/Application Support/CCC'
    root = base/'wave'
    skills = home/'.agents/skills'
    cur, back = root/'current', root/'previous'
    history = []

    def run(label, *args, ok=True):
        cmd = args or ('setup',)
        proc = subprocess.run([binary, *cmd], env=env, cwd=home, capture_output=True, text=True)
        assert (proc.returncode == 0) == ok, (label, proc.stderr[-300:])
        history.append((label, proc.returncode, proc.stdout.replace(str(home), 'HOME')))
        return proc

    skills.mkdir(mode=0o700, parents=True)
    (skills/'ccc').write_text('foreign')
    run('skill conflict', ok=False)
    assert not cur.is_symlink() and (skills/'ccc').read_text() == 'foreign'
    (skills/'ccc').unlink()
    root.chmod(0o755)
    run('public root', ok=False)
    root.chmod(0o700)
    cur.symlink_to(home/'absent')
    run('dangling current', ok=False)
    assert cur.readlink() == home/'absent'
    cur.unlink()
    run('fresh')
    assert not (base/'diagnostics.enabled').exists()
    assert not back.is_symlink()
    viewer = (base/'dashboard/viewer').read_bytes()
    first = cur.resolve(strict=True)
    snapshot = tree(first)
    with (root/'.lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        run('installer busy', ok=False)
    assert cur.resolve() == first
    run('enable', 'setup', '--logging', 'on')
    second = cur.resolve(strict=True)
    assert first != second and back.resolve() == first
    assert (base/'diagnostics.enabled').read_bytes() == b'on'
    with (first/'.ccc-owned').open('rb') as lease:
        fcntl.flock(lease, fcntl.LOCK_SH)
        assert 'still using' in run('previous busy', ok=False).stderr
    key = base/'dashboard/key'
    key.rename(base/'saved')
    run('viewer failure', ok=False)
    assert cur.resolve() == second and back.resolve() == first
    assert set(root.glob('build-*')) == {first, second}
    (base/'saved').rename(key)
    run('preserve')
    assert not first.exists() and back.resolve() == second
    assert (base/'diagnostics.enabled').read_bytes() == b'on'
    run('disable', 'setup', '--logging', 'off')
    assert not (base/'diagnostics.enabled').exists()
    missing = cur/'scripts/wave/connection_action.py'
    broken = cur.resolve()
    missing.unlink()
    repair = run('repair', 'doctor', '--repair', ok=False)
    assert 'Restoring' in repair.stderr and 'setup incomplete' in repair.stderr
    assert missing.is_file() and cur.resolve() != broken and back.resolve() == broken
    assert 'Restoring' not in run('repeat', 'doctor', '--repair', ok=False).stderr
    assert tree(cur.resolve()) == snapshot
    assert (base/'dashboard/viewer').read_bytes() == viewer
    for name in SKILLS:
        assert (skills/name).readlink() == cur/'.agents/skills'/name
    run('remove', 'uninstall')
    assert not list(root.glob('build-*')) and not cur.is_symlink()
    assert not any((skills/name).is_symlink() for name in SKILLS)
    return history, snapshot


def upgrade(released, candidate):
    """Cross-build link migration, retention and settings on an isolated home."""
    with TemporaryDirectory(prefix='ccc migration ') as tmp:
        home = Path(tmp).resolve()
        base = home/'Library/Application Support/CCC'
        root = base/'wave'
        current = root/'current'
        previous = root/'previous'
        env = dict(HOME=str(home), PATH='/usr/bin:/bin')

        def install(binary, *args):
            subprocess.run([Path(binary).resolve(), 'setup', *args], cwd=home, env=env,
                           check=True, capture_output=True)
            return current.resolve(strict=True)

        first = install(released, '--logging', 'on')
        viewer = (base/'dashboard/viewer').read_bytes()
        second = install(candidate)
        assert previous.resolve(strict=True) == first != second
        assert (base/'diagnostics.enabled').read_bytes() == b'on'
        assert (base/'dashboard/viewer').read_bytes() == viewer
        assert all((home/'.agents/skills'/name/'SKILL.md').resolve(strict=True)
                   == second/'.agents/skills'/name/'SKILL.md' for name in SKILLS)
        third = install(candidate, '--logging', 'off')
        assert previous.resolve(strict=True) == second != third
        assert not first.exists() and not (base/'diagnostics.enabled').exists()
        print('PASS upgrade, retained viewer, skills and build rotation')


def compare(before, after):
    os.umask(0o077)
    results = []
    for binary in [before, after]:
        with TemporaryDirectory(prefix='ccc install ') as tmp:
            results.append(exercise(Path(binary).resolve(), Path(tmp).resolve()))
    left, right = results
    for old, new in zip(left[0], right[0]):
        assert old == new, (old[0], new[0])
    assert left[1] == right[1], 'payload content or permissions changed'
    print('PASS', len(left[0]), 'installer cases,', len(left[1]), 'entries')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('requires enabled assertions')
    if len(sys.argv) == 4 and sys.argv[1] == '--upgrade':
        upgrade(*sys.argv[2:])
    else:
        compare(*sys.argv[1:])
