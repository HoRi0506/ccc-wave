"""Opt-in compaction of explicitly selected, confirmed first-revision runs."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import zlib

from plan import digest, require
from retention_guard import eligible
from run_archive import restore
from run_snapshot import LIMIT, hashes, opened, read, snapshot
from storage_settings import compact_enabled, settings


def enabled(policy):
    return policy == settings() and compact_enabled(policy)


def compare_restore(archive, row, files):
    with tempfile.TemporaryDirectory(dir=archive.parent) as scratch:
        target = Path(scratch)/'evidence'
        result = restore(archive, row['sha256'], target)
        require(result['snapshot'] == row['snapshot'], 'different snapshot')
        for name, data in files.items():
            require(read(target/(name+'.record'), 1048576) == data, 'restore mismatch')


def sync(path, directory=False):
    fd = opened(path, directory)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def compact_one(folder, dest, policy, row):
    archive = dest/(row['snapshot']+'.gz')
    with snapshot(folder, policy['days']) as files:
        require(digest(hashes(files)) == row['snapshot'], 'run changed')
        compare_restore(archive, row, files)
    # Recheck eligibility after potentially slow extraction. A newly pinned,
    # reopened or changed run must be left untouched.
    with snapshot(folder, policy['days']) as current:
        require(current == files, 'changed during restore')
        # Retain session markers, locks, and a durable pointer for evidence recovery.
        originals = {k: v for k, v in files.items() if k.endswith('.json')}
        size = sum(map(len, originals.values()))
        receipt = json.dumps(dict(archive=str(archive), sha256=row['sha256'],
                                  snapshot=row['snapshot']), sort_keys=True).encode()
        if not eligible(enabled(policy), policy['days'], row['state'], True,
                        size, row['archive_bytes'] + len(receipt)):
            return
        sync(archive)
        sync(dest, True)
        marker = folder/'compacted.json'
        require(hashlib.sha256(read(archive, 2 * LIMIT)).hexdigest() == row['sha256'],
                'archive changed')
        with marker.open('xb') as stream:
            row['compaction'] = 'incomplete'
            os.fchmod(stream.fileno(), 0o600)
            stream.write(receipt)
            stream.flush()
            os.fsync(stream.fileno())
        sync(folder, True)
        row['removed_bytes'] = 0
        row['receipt_bytes'] = len(receipt)
        require(hashlib.sha256(read(archive, 2 * LIMIT)).hexdigest() == row['sha256'],
                'archive changed')
        require(enabled(policy), 'policy changed')
        for name, data in originals.items():
            require(not os.path.lexists(folder/'PIN'), 'pinned during cleanup')
            path = folder/name
            require(read(path, 1048576) == data, 'modified record')
            path.unlink()
            row['removed_bytes'] += len(data)
        row['compaction'] = 'complete'


def compact_selected(dest, folders, policy, rows):
    for row in rows:
        if row['state'] not in ('copied', 'exists'):
            continue
        row['compaction'] = 'held'
        try:
            compact_one(folders[row['position']-1], dest, policy, row)
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError,
                OverflowError, RecursionError, EOFError, zlib.error):
            continue
    return dict(removed_bytes=sum(r.get('removed_bytes', 0) for r in rows),
                receipt_bytes=sum(r.get('receipt_bytes', 0) for r in rows))
