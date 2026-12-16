"""Opt-in batch copies to a private directory. No implicit discovery or deletion."""
import fcntl
import os
import stat
from pathlib import Path

from archive_fit import choose
from plan import require
from run_archive import backup
from run_snapshot import private_dir
from storage_preview import batch


def inventory(dest):
    used = 0
    names = set()
    for item in dest.iterdir():
        info = item.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and not info.st_mode & 0o077 and info.st_nlink == 1,
                'use a dedicated private archive directory')
        names.add(item.name)
        used += info.st_size
    return used, names


def maintain(dest, paths):
    private_dir(dest)
    folders = [Path(path) for path in paths]
    require(all(not dest.is_relative_to(p.resolve()) and not p.resolve().is_relative_to(dest)
                for p in folders), 'separate archives from runs')
    fd = os.open(dest, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        used, names = inventory(dest)
        report = batch(folders)
        policy = report['policy']
        limit = policy['limit_mib'] * 1024**2
        candidates = []
        seen = set()
        for row in report['items']:
            if row['state'] != 'eligible':
                continue
            key = row['snapshot']
            if key + '.gz' in names:
                row['state'] = 'exists'
            elif key in seen:
                row['state'] = 'duplicate'
            else:
                candidates.append(row)
                seen.add(key)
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
            row.update(result)
        return dict(state='processed', items=report['items'], policy=policy,
                    archive_bytes=used, limit_bytes=limit, automatic_deletion=False)
    finally:
        os.close(fd)
