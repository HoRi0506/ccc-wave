"""Non-destructive first-revision snapshots. No discovery or cleanup of user folders."""
from contextlib import contextmanager, ExitStack
import fcntl
import hashlib
import json
import os
import re
import stat
import time

from plan import digest, require
from research import unique_keys

LIMIT = 16 * 1024 * 1024
LOCK = re.compile(r'\.child-[a-f0-9]{32}\.lock')
# Empty observation markers are transient. Aggregate counts live in frame.json.
CALL = re.compile(r'\.call-[1-9][0-9]?-(?:started|sent|saved)')
RECORD = re.compile(r'(?:plan|approved|reserved|result|testing|checks|structure|integrated|finished|'
                    r'frame|delivery|odyssey-0|confirm-0|(?:work|review|final)-[1-8](?:-repair)?)\.json')


def private_dir(folder):
    info = folder.lstat()
    require(folder.is_absolute() and folder.resolve() == folder and stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.getuid() and not info.st_mode & 0o077, 'expected private directory')


def opened(path, directory=False):
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    fd = os.open(path, flags | (os.O_DIRECTORY if directory else 0))
    try:
        info = os.fstat(fd)
        require(info.st_uid == os.getuid() and not info.st_mode & 0o077
                and (directory or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1)),
                'unsafe record')
        return fd
    except BaseException:
        os.close(fd)
        raise


def read(path, bound):
    with os.fdopen(opened(path), 'rb') as stream:
        data = stream.read(bound + 1)
        require(len(data) <= bound, 'record exceeds limit')
        return data


def hashes(files):
    return {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}


def validate(files):
    from run_gate import eligible
    from run_index import valid
    require(valid(hashes(files)), 'invalid record index')
    require(all(RECORD.fullmatch(k) or k.startswith('sessions/') for k in files),
            'unrecognized run data')

    def doc(name):
        require(name+'.json' in files, 'missing receipt')
        return json.loads(files[name+'.json'], object_pairs_hook=unique_keys)

    plan, result, frame = doc('plan'), doc('result'), doc('frame')
    head, output = digest(plan), digest(result)
    require(plan['plan']['mode'] == 'code' and plan.get('revision', 1) == frame['revision'] == 1
            and not frame['demo'] and result['state'] == 'reviewed_candidates'
            and doc('reserved') == doc('approved') == head
            and doc('testing') == doc('integrated') == output
            and doc('checks')['state'] == 'verified'
            and eligible(doc('finished'), doc('delivery'), head, output), 'unconfirmed run')
    rows = frame['rows']
    require([r[3] for r in rows if r[0] == 'result'] == ['verified']
            and all(r[3] == 'verified' for r in rows), 'incomplete or repaired run')
    lanes = len(plan['plan']['tasks'])
    require(1 <= lanes <= 8, 'invalid lane count')
    expected = {('odyssey', 0), ('confirm', 0), ('checks', 0), ('result', 0)}
    from approval_policy import stages
    if 'confirm' not in stages(plan):
        require('confirm-0.json' not in files, 'unexpected confirmation')
        expected.remove(('confirm', 0))
    expected.update((stage, lane) for lane in range(1, lanes+1)
                    for stage in ('work', 'review', 'final'))
    require(len(rows) == len(expected) and {(r[0], r[1]) for r in rows} == expected,
            'incomplete stage list')
    for stage, lane in expected:
        if stage in ('checks', 'result'):
            continue
        receipt = doc(f'{stage}-{lane}')
        if stage != 'work':
            require(receipt['reply']['verdict'] == 'pass', 'missing approval')
        require('sessions/'+receipt['session'] in files, 'missing session evidence')


@contextmanager
def snapshot(folder, days):
    private_dir(folder)
    require(type(days) is int and 0 <= days <= 36500, 'invalid minimum age')
    with ExitStack() as stack:
        def lock(path, directory=False):
            fd = opened(path, directory)
            stack.callback(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not directory:
                require(os.fstat(fd).st_size == 0, 'nonempty lock')

        lock(folder/'.runner.lock')
        lock(folder, True)
        files = {}
        remaining = LIMIT
        latest = folder.stat().st_mtime

        def collect(path):
            nonlocal remaining, latest
            require(len(files) < 512, 'too many records')
            name = str(path.relative_to(folder))
            files[name] = read(path, min(remaining, 1048576))
            remaining -= len(files[name])
            latest = max(latest, path.lstat().st_mtime)

        for entry in folder.iterdir():
            if entry.name == '.runner.lock':
                continue
            if LOCK.fullmatch(entry.name) or CALL.fullmatch(entry.name):
                lock(entry)
            elif entry.name == 'sessions':
                private_dir(entry)
                for path in entry.iterdir():
                    collect(path)
            else:
                require(RECORD.fullmatch(entry.name), 'protected, active or unknown run')
                collect(entry)
        validate(files)
        require(time.time() - latest >= days * 86400, 'run too recent')
        yield files
