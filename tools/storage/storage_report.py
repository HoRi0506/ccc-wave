"""Read-only disk estimate for explicitly selected local CCC run folders."""
import argparse
import json
import os
from pathlib import Path
import stat

from storage_totals import summarize_auto


def rows(folder, category, seen):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        fd = os.open(folder, flags)
    except OSError as exc:
        raise ValueError('expected a readable directory, not a link') from exc
    try:
        root = os.fstat(fd)
        if root.st_uid != os.getuid():
            raise ValueError('expected an owned directory')
        yield from _walk(fd, category, root.st_dev, seen)
    finally:
        os.close(fd)


def _walk(fd, category, device, seen):
    with os.scandir(fd) as entries:
        for entry in entries:
            meta = entry.stat(follow_symlinks=False)
            key = (meta.st_dev, meta.st_ino)
            if key in seen or meta.st_dev != device or meta.st_uid != os.getuid():
                continue
            seen.add(key)
            if stat.S_ISDIR(meta.st_mode):
                flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                child = os.open(entry.name, flags, dir_fd=fd)
                try:
                    if not os.path.samestat(meta, os.fstat(child)):
                        raise ValueError('directory changed during scan')
                    yield from _walk(child, category, device, seen)
                finally:
                    os.close(child)
            elif stat.S_ISREG(meta.st_mode):
                yield category, meta.st_size, meta.st_blocks * 512


def report(runs, base):
    folders = [('run', path) for path in runs]
    for name in ('dashboard', 'scopes'):
        if (base / name).exists():
            folders.append((name, base / name))
    seen = set()
    totals = summarize_auto(row for category, path in folders for row in rows(path, category, seen))
    return {k: dict(files=count, logical_bytes=size, allocated_bytes=blocks)
            for k, (count, size, blocks) in totals.items()}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs', nargs='*', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(report(args.runs, Path.home() / 'Library/Application Support/CCC'), indent=2))
    except (OSError, ValueError):
        parser.error('incomplete scan: check directory ownership, links and concurrent changes')
