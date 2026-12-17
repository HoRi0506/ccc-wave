"""Opt-in batch copies to a private directory. No implicit discovery or deletion."""
import fcntl
import os
import stat
import zlib
from pathlib import Path

from archive_fit import choose
from archive_identity import verify
from archive_totals import totals
from plan import digest, require
from run_archive import backup, unpack
from run_snapshot import LIMIT, hashes, private_dir, read
from storage_preview import batch


def inventory(dest):
    """Stream the archive directory. Only the selected snapshots need name lookups."""
    used = 0
    with os.scandir(dest) as entries:
        for item in entries:
            info = item.stat(follow_symlinks=False)
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                    and not info.st_mode & 0o077 and info.st_nlink == 1,
                    'use a dedicated private archive directory')
            used += info.st_size
    return used


def check_existing(path, row):
    """Verify a bounded copy against the preview, without replacing it on failure."""
    try:
        raw = read(path, 2 * LIMIT)
        checksum = verify(raw, row['snapshot'], unpack, lambda files: digest(hashes(files)))
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError,
            OverflowError, RecursionError, EOFError, zlib.error):
        row['state'] = 'unverified'
        return
    row.update(state='exists', sha256=checksum, archive_bytes=len(raw))


def maintain(dest, paths, *, compact=False):
    private_dir(dest)
    folders = [Path(path) for path in paths]
    require(all(not dest.is_relative_to(p.resolve()) and not p.resolve().is_relative_to(dest)
                for p in folders), 'separate archives from runs')
    fd = os.open(dest, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        used = inventory(dest)
        report = batch(folders)
        policy = report['policy']
        if compact:
            from archive_compact import enabled, compact_selected
            require(enabled(policy), 'enable selected compaction with csetup storage compact on')
        limit = policy['limit_mib'] * 1024**2
        candidates = []
        seen = set()
        for row in report['items']:
            if row['state'] != 'eligible':
                continue
            key = row['snapshot']
            row['source_bytes'] = row['bytes']
            if key in seen:
                row['state'] = 'duplicate'
                continue
            seen.add(key)
            if os.path.lexists(dest/(key+'.gz')):
                check_existing(dest/(key+'.gz'), row)
            else:
                candidates.append(row)
        selected = choose([(r['snapshot'], r['compressed_bytes']) for r in candidates],
                          max(0, limit-used))
        for i, row in enumerate(candidates):
            if i not in selected:
                row['state'] = 'over_limit'
                continue
            key = row['snapshot']
            folder = folders[row['position']-1]
            try:
                result = backup(folder, policy['days'], key, dest/(key+'.gz'),
                                max_bytes=limit-used)
            except (ValueError, OSError):
                row['state'] = 'held'
                continue
            used += result['bytes']
            row.update(result, archive_bytes=result['bytes'])
        summary = totals(report['items'])
        if compact:
            summary.update(compact_selected(dest, folders, policy, report['items']))
            # Logical file content only, including new archives and receipts.
            summary['net_reduction_bytes'] = (summary['removed_bytes'] -
                summary['receipt_bytes'] - summary['added_bytes'])
            summary['reclaimed_bytes'] = None  # physical blocks are not measured
        return dict(state='processed', items=report['items'], policy=policy,
                    archive_bytes=used, limit_bytes=limit, automatic_deletion=False,
                    totals=summary)
    finally:
        os.close(fd)
