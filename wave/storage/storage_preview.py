"""Preview a bounded selection, never enumerate unrelated project directories."""
from pathlib import Path

from plan import require
from run_archive import preview
from run_snapshot import private_dir
from storage_policy import summary
from storage_settings import settings


def inspect(folder, days, seen):
    try:
        private_dir(folder)
        meta = folder.stat()
        key = (meta.st_dev, meta.st_ino)
        if key in seen:
            return dict(state='duplicate')
        seen.add(key)
        return preview(folder, days)
    except BlockingIOError:
        return dict(state='busy')
    except (ValueError, OSError, KeyError, IndexError, TypeError, RecursionError, OverflowError) as exc:
        return dict(state='recent' if str(exc) == 'run too recent' else 'protected')


def batch(paths):
    require(1 <= len(paths) <= 32, 'select 1 to 32 run directories')
    policy = settings()
    seen = set()
    items = [dict(position=i, **inspect(Path(path), policy['days'], seen))
             for i, path in enumerate(paths, 1)]
    selected = ((row['bytes'], row['compressed_bytes']) for row in items
                if row['state'] == 'eligible')
    totals = summary(selected, policy['limit_mib'] * 1024 * 1024)
    return dict(state='preview', policy=policy, items=items, eligible=totals,
                over_limit=totals['over_bytes'] > 0, automatic_deletion=False)
