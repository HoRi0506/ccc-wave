"""Per-conversation recovery pointers. No task text, credentials or model calls."""
import os
from pathlib import Path
import sys

from plan import digest, load, save
from session_scope import location, session


def directory():
    return location(create=True).with_suffix('.pending')


def note(folder, receipt, status):
    if not session():
        return
    try:
        base = directory()
        if status == 'pending':
            base.mkdir(mode=0o700, exist_ok=True)
        if not safe(base):
            return
        path = base / digest(str(folder))
        if status != 'pending':
            path.unlink(missing_ok=True)
        elif not path.exists() and len(list(base.iterdir())) < 32:
            save(path, dict(folder=str(folder), receipt=digest(receipt)))
    except (ValueError, OSError):
        pass


def safe(base):
    return (base.is_dir() and base.resolve() == base and base.stat().st_uid == os.getuid()
            and not base.stat().st_mode & 0o077)


def resume(viewer):
    if not viewer or not session() or 'CCC_LIVE_SOCKET' in os.environ:
        return
    from controller import private
    import flow
    from completion import sync
    base = directory()
    if not safe(base):
        return
    os.environ['CCC_LIVE_SOCKET'] = viewer[1]
    try:
        # Bound work per setup even if the viewer has become unresponsive.
        attempts = 0
        for path in sorted(base.iterdir(), key=lambda p:p.lstat().st_mtime)[:32]:
            try:
                # Rotate stale pointers so a missing run cannot starve later receipts.
                os.utime(path, follow_symlinks=False)
                link = load(path)
                folder = Path(link['folder'])
                if path.name != digest(str(folder)) or not folder.is_absolute():
                    continue
                try:
                    folder.lstat()
                except FileNotFoundError:
                    # Drop only our pointer for a vanished local temporary run.
                    # Other locations may be removable volumes currently offline.
                    if (folder.is_relative_to('/private/tmp') and folder.resolve()==folder
                            and not os.path.lexists(folder)):
                        path.unlink(missing_ok=True)
                    continue
                private(folder)
                if link['receipt'] != digest(load(folder/'finished.json')):
                    continue
                attempts += 1
                state = sync(folder,flow.finish)
                if state['delivery'] == 'pending':
                    break
            except (ValueError, OSError, KeyError, TypeError):
                print('Dashboard: pending receipt needs review.', file=sys.stderr)
            if attempts >= 2:
                break
    finally:
        os.environ.pop('CCC_LIVE_SOCKET',None)
